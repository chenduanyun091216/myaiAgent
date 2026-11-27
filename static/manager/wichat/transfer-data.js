/* Binary transfer protocol. Credit is returned only after a successful local write. */
(() => {
  const WINDOW = 1024 * 1024;
  const CHUNK = 64 * 1024;
  const MAX_SIZE = 8 * 1024 ** 3;
  const encoder = new TextEncoder();
  const hex = buffer => Array.from(new Uint8Array(buffer), b => b.toString(16).padStart(2, '0')).join('');
  const randomId = () => hex(crypto.getRandomValues(new Uint8Array(16)).buffer);

  async function digest(bytes) {
    if (crypto.subtle) return crypto.subtle.digest('SHA-256', bytes);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const words = [];
    let offset = 0;
    for (; offset + 4 <= bytes.length; offset += 4) words.push(view.getInt32(offset));
    let tail = 0;
    for (let index = 0; offset + index < bytes.length; index++) tail |= bytes[offset + index] << (24 - index * 8);
    if (offset < bytes.length) words.push(tail);
    const hash = globalThis.CryptoJS.SHA256(globalThis.CryptoJS.lib.WordArray.create(words, bytes.length));
    const result = new DataView(new ArrayBuffer(32));
    hash.words.forEach((word, index) => result.setInt32(index * 4, word));
    return result.buffer;
  }

  function fingerprint(sdp) {
    const values = [...new Set(Array.from(sdp.matchAll(/^a=fingerprint:sha-256 ([\da-f:]{95})\r?$/gim), match => match[1].toLowerCase()))];
    if (values.length !== 1) throw new Error('无法核验直传连接');
    return values[0];
  }

  async function connectionCode(offer, answer) {
    const bytes = encoder.encode('wichat-transfer-v1\n' + fingerprint(offer) + '\n' + fingerprint(answer));
    return hex(await digest(bytes)).slice(0, 32).match(/.{4}/g).join(' ');
  }

  async function nextHash(previous, bytes) {
    // Each digest commits to the previous chunks and this chunk, using bounded memory.
    const block = new Uint8Array(32 + bytes.byteLength);
    block.set(new Uint8Array(previous));
    block.set(new Uint8Array(bytes), 32);
    return digest(block);
  }

  function checkSdp(sdp) {
    if (typeof sdp !== 'string' || sdp.length > 12000 ||
        / typ relay\b/i.test(sdp) || (sdp.match(/^m=/gm) || []).length !== 1 ||
        !/^m=application /m.test(sdp)) throw new Error('直传协商无效或使用了中继');
    fingerprint(sdp);
    return sdp;
  }

  async function checkDirect(connection) {
    const stats = await connection.getStats();
    const transport = [...stats.values()].find(record => record.type === 'transport' && record.selectedCandidatePairId);
    const pair = stats.get(transport?.selectedCandidatePairId);
    const allowed = id => ['host', 'srflx', 'prflx'].includes(stats.get(id)?.candidateType);
    if (!pair || !allowed(pair.localCandidateId) || !allowed(pair.remoteCandidateId)) {
      throw new Error('无法确认双方直连，传输已停止');
    }
  }

  function transfer(channel, options) {
    const { file, item, writer, onProgress, onSaved, onDone, onError } = options;
    let sent = 0, durable = 0, pending = 0, queued = 0, hash = new Uint8Array(32);
    let localReady = false, remoteReady = false, pumping = false, ended = false, stopped = false;
    let queue = Promise.resolve();
    channel.binaryType = 'arraybuffer';
    channel.bufferedAmountLowThreshold = WINDOW / 2;
    const control = message => channel.send(JSON.stringify(message));

    function fail(error) {
      if (stopped) return;
      stopped = true;
      onError(error);
    }

    async function pump() {
      if (!file || !localReady || !remoteReady || pumping || stopped || ended) return;
      pumping = true;
      try {
        while (!stopped && sent < file.size && sent - durable < WINDOW &&
               channel.bufferedAmount < WINDOW / 2) {
          const length = Math.min(options.chunk, file.size - sent, WINDOW - (sent - durable));
          const bytes = await file.slice(sent, sent + length).arrayBuffer();
          if (bytes.byteLength !== length) throw new Error('源文件已变化，请重新选择');
          hash = await nextHash(hash, bytes);
          if (stopped) return;
          channel.send(bytes);
          sent += length;
        }
        if (!stopped && sent === file.size && durable === file.size) {
          ended = true;
          control({ type: 'end', size: sent, hash: hex(hash) });
        }
      } catch (error) {
        fail(error);
      } finally {
        pumping = false;
      }
    }

    async function receive(data) {
      if (stopped) return;
      if (data instanceof ArrayBuffer) {
        await writer.write(data);
        if (stopped) return;
        hash = await nextHash(hash, data);
        if (stopped) return;
        pending -= data.byteLength;
        durable += data.byteLength;
        control({ type: 'ack', bytes: durable });
        onProgress(durable);
        return;
      }
      const message = JSON.parse(data);
      if (message.type === 'ready' && !remoteReady && message.name === item.name && message.size === item.size) {
        remoteReady = true;
        void pump();
      } else if (!localReady || !remoteReady) {
        throw new Error('双方尚未完成连接核验');
      } else if (file && message.type === 'ack' && Number.isSafeInteger(message.bytes) &&
                 message.bytes > durable && message.bytes <= sent) {
        durable = message.bytes;
        onProgress(durable);
        void pump();
      } else if (!file && message.type === 'end' && !ended &&
                 message.size === durable && durable === item.size && message.hash === hex(hash)) {
        ended = true;
        await writer.close();
        if (stopped) return;
        onSaved();
        if (!stopped) control({ type: 'received' });
      } else if (file && message.type === 'received' && ended) {
        control({ type: 'receipt' });
        onDone();
      } else if (!file && message.type === 'receipt' && ended) {
        onDone();
      } else {
        throw new Error('文件大小、校验值或传输顺序不一致');
      }
    }

    channel.onbufferedamountlow = () => void pump();
    channel.onmessage = ({ data }) => {
      if (stopped) return;
      if (++queued > 256) {
        fail(new Error('直传接收队列已满'));
        return;
      }
      if (data instanceof ArrayBuffer) {
        if (!writer || !localReady || !remoteReady || ended || !data.byteLength ||
            data.byteLength > CHUNK || pending + data.byteLength > WINDOW ||
            durable + pending + data.byteLength > item.size) {
          fail(new Error('收到无效的文件分片'));
          return;
        }
        pending += data.byteLength;
      } else if (typeof data !== 'string' || data.length > 2048) {
        fail(new Error('直传指令无效'));
        return;
      }
      queue = queue.then(() => receive(data)).catch(fail).finally(() => { queued--; });
    };
    return {
      confirm() {
        localReady = true;
        control({ type: 'ready', name: item.name, size: item.size });
        void pump();
      },
      stop() { stopped = true; },
    };
  }

  globalThis.WiChatTransferData = { CHUNK, MAX_SIZE, randomId, checkSdp, checkDirect, connectionCode, transfer };
})();
