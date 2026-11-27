(() => {
  window.createWiChatTransferSession = ({ panel, exchange, file, invitation, notify, onClose }) => {
    const $ = name => panel.querySelector('[data-transfer-' + name + ']');
    const data = WiChatTransferData;
    const tab = data.randomId();
    const id = invitation?.id || data.randomId();
    let item = invitation || { name: file.name, size: file.size };
    let active, timer, stored, stopTask, recordTask, publishedAt, leased = false, stopped = false, closed = false;
    let epoch = 0, lastProgress = 0, lastCheck = 0;
    let cancelRequested = false;

    const signal = (action, fields = {}) => exchange({ action, id, tab, ...fields });
    const format = bytes => bytes < 1024 ? bytes + ' B' :
      (bytes / (bytes < 1024 ** 3 ? 1024 ** 2 : 1024 ** 3)).toFixed(2) + (bytes < 1024 ** 3 ? ' MiB' : ' GiB');
    const showStatus = text => { $('status').textContent = text; };

    function showFile() {
      $('file').textContent = item.name;
      $('file').title = item.name;
      $('size').textContent = format(item.size);
      $('file').hidden = false;
    }

    function showResult(text) {
      $('result').textContent = text;
      $('result').hidden = false;
    }

    function progress(bytes) {
      lastProgress = Date.now();
      if (bytes > 0 && active && !active.transferring) {
        active.transferring = true;
        showStatus(file ? '正在发送，对方正在写入文件…' : '正在写入文件…');
      }
      if (bytes > 0 && bytes < item.size && lastProgress - (active?.lastPaint || 0) < 100) return;
      if (active) active.lastPaint = lastProgress;
      $('progress').max = item.size || 1;
      $('progress').value = item.size ? bytes : 1;
      $('bytes').textContent = format(bytes) + ' / ' + format(item.size);
      $('percent').textContent = (item.size ? Math.floor(100 * bytes / item.size) : 100) + '%';
    }

    async function closePeer(cancellation) {
      const peer = active;
      active = null;
      $('verify').hidden = true;
      peer?.protocol?.stop();
      if (cancellation) await cancellation;
      if (!peer) return;
      peer.pc.close();
      if (peer.commit) await peer.commit.catch(() => {});
      if (peer.writer && !peer.saved) await peer.writer.discard();
      return peer.saved;
    }

    function stop(text) {
      if (stopTask) return stopTask;
      stopped = true;
      epoch++;
      clearTimeout(timer);
      // Publish the explicit cancellation before closing WebRTC, which may trigger a remote error event.
      const cancellation = leased && cancelRequested ? signal('cancel').catch(() => null) : null;
      stopTask = closePeer(cancellation).then(async saved => {
        if (!closed) {
          const downloading = $('download').dataset.started;
          $('cancel').textContent = saved ? (downloading ? '已保存，清理并关闭' : '丢弃临时文件') : '关闭';
          showStatus(saved ? (downloading ? '下载已发起，请查看浏览器下载进度' : '已接收并校验，请下载文件') : text);
        }
        await recordTask;
        if (leased && !(await cancellation)?.cancelled) await signal('release').catch(() => {});
      });
      return stopTask;
    }

    async function close(keepDownload = false) {
      if (closed) return;
      closed = true;
      panel.hidden = true;
      await stop('直传已结束');
      if (stored && !keepDownload) await stored.discard();
      $('download').removeAttribute('href');
      onClose();
    }

    function remoteCancelled() {
      if (stopped || active?.done) return;
      if (active?.saved) {
        peerFailed(active, new Error('对方已取消直连'));
        return;
      }
      const message = '对方已取消直连';
      notify(message);
      void stop(message);
    }

    async function connectionFailed(peer, error) {
      if (peer !== active || stopped || peer.checkingFailure || peer.done) return;
      peer.checkingFailure = true;
      const state = await signal('poll').catch(() => null);
      if (peer !== active || stopped) return;
      if (state?.cancelled) remoteCancelled();
      else peerFailed(peer, error);
    }

    function peerFailed(peer, error) {
      if (peer !== active || stopped) return;
      if (file && peer.done) return;
      if (peer.saved) {
        if (item.automatic) void close(true);
        else void stop('已接收并校验，请下载文件');
      } else if (item.automatic) {
        notify(error.message);
        void stop(error.message);
      } else if (file) {
        showResult('本次未完成：' + error.message);
        const generation = ++epoch;
        clearTimeout(timer);
        void closePeer().then(async () => {
          $('meter').hidden = true;
          await signal('reset', { peer: peer.id });
          schedule(generation, 0);
        }).catch(error => void stop(error.message));
      } else {
        void stop(error.message || '直传失败');
      }
    }

    function createPeer(result) {
      const pc = new RTCPeerConnection({ iceServers: [] });
      const peer = { id: result.peer, participant: result.participant, pc, started: Date.now() };
      active = peer;
      pc.onconnectionstatechange = () => {
        if (['failed', 'closed'].includes(pc.connectionState)) void connectionFailed(peer, new Error('未能维持直连，请检查网络'));
      };
      showStatus('正在建立直连…');
      return peer;
    }

    async function publishSdp(peer, type) {
      const pc = peer.pc;
      await pc.setLocalDescription();
      if (pc.iceGatheringState !== 'complete') {
        await new Promise((resolve, reject) => {
          function cleanup() {
            clearTimeout(timeout);
            pc.removeEventListener('icegatheringstatechange', changed);
          }
          function changed() {
            if (pc.iceGatheringState !== 'complete') return;
            cleanup();
            resolve();
          }
          const timeout = setTimeout(() => {
            cleanup();
            reject(new Error('收集直连地址超时，请检查网络'));
          }, 8000);
          pc.addEventListener('icegatheringstatechange', changed);
          changed();
        });
      }
      if (peer !== active || stopped) return;
      await signal(type, { peer: peer.id, sdp: data.checkSdp(pc.localDescription.sdp) });
    }

    function attachChannel(peer, channel) {
      if (peer.channel || channel.label !== 'wichat-file-v1' || !channel.ordered ||
          channel.maxRetransmits !== null || channel.maxPacketLifeTime !== null) {
        channel.close();
        peerFailed(peer, new Error('直传通道不符合协议'));
        return;
      }
      peer.channel = channel;
      channel.onerror = () => void connectionFailed(peer, new Error('直传通道出错'));
      channel.onclose = () => void connectionFailed(peer, new Error('直连通道已断开'));
      async function open() {
        try {
          if (peer !== active || stopped || peer.protocol) return;
          // Install the message handler before the remote side can complete its verification.
          const chunk = Math.min(data.CHUNK, peer.pc.sctp.maxMessageSize);
          if (chunk < 1024) throw new Error('浏览器协商的分片大小过小');
          peer.protocol = data.transfer(channel, {
            file, item, chunk,
            writer: file ? null : {
              write: bytes => peer.writer.write(bytes),
              close: () => {
                peer.commit = peer.writer.close(() => stopped || peer !== active).then(url => {
                  if (!url) return;
                  peer.saved = true;
                  stored = peer.writer;
                  if (!closed) {
                    $('download').href = url;
                    $('download').download = item.name;
                    $('download').hidden = false;
                  }
                });
                return peer.commit;
              },
            },
            onProgress: progress,
            onSaved() {
              if (stopped) return;
              if (item.automatic) {
                $('download').click();
                notify('文件已校验，已发起浏览器下载');
              } else {
                showStatus('已接收并校验，请下载文件');
              }
            },
            onDone() {
              peer.done = true;
              if (file) {
                recordTask = signal('complete').catch(error => {
                  if (error.status && error.status < 500) throw error;
                  return signal('complete');
                }).catch(() => notify('文件已接收，聊天记录保存失败'));
              }
              if (item.automatic) {
                if (file) notify('对方已接收并校验文件');
                void close(!file);
              } else if (file) {
                showStatus('对方已接收，等待下一次领取');
                showResult(peer.participant + ' 已接收');
              } else {
                void stop('已接收并校验，请下载文件');
              }
            },
            onError: error => void connectionFailed(peer, error),
          });
          await data.checkDirect(peer.pc);
          if (item.automatic) {
            await beginTransfer(peer);
            return;
          }
          const local = peer.pc.localDescription.sdp, remote = peer.pc.remoteDescription.sdp;
          const code = await data.connectionCode(file ? local : remote, file ? remote : local);
          if (peer !== active || stopped) return;
          $('peer').textContent = '对方账号：' + peer.participant;
          $('code').textContent = code;
          $('confirm').disabled = false;
          $('verify').hidden = false;
          showStatus('直连已建立，等待核对连接码');
        } catch (error) {
          peerFailed(peer, error);
        }
      }
      channel.onopen = open;
      if (channel.readyState === 'open') void open();
    }

    async function sync(result) {
      if (active && active.id !== result.peer) {
        const done = active.done;
        await closePeer();
        if (!file) throw new Error('发送方已退出直传');
        if (!done) showResult('对方已退出本次直传');
        $('meter').hidden = true;
      }
      if (!result.peer) {
        if (item.automatic && Date.now() - publishedAt > 12000) {
          throw new Error('接收人不在线或暂时无法接收');
        }
        showStatus(item.automatic ? '正在连接接收人…' : '邀请已发出，等待对方领取');
        return;
      }
      if (!active) {
        if (file) {
          const peer = createPeer(result);
          attachChannel(peer, peer.pc.createDataChannel('wichat-file-v1'));
          await publishSdp(peer, 'offer');
        } else if (result.sdp) {
          const peer = createPeer(result);
          peer.pc.ondatachannel = event => attachChannel(peer, event.channel);
          await peer.pc.setRemoteDescription({ type: 'offer', sdp: data.checkSdp(result.sdp) });
          await publishSdp(peer, 'answer');
        } else {
          showStatus('等待发送方发起连接…');
        }
      } else if (file && result.sdp && !active.pc.remoteDescription) {
        await active.pc.setRemoteDescription({ type: 'answer', sdp: data.checkSdp(result.sdp) });
      }
      if (active && !active.done) {
        if (item.automatic && !active.confirmed && Date.now() - active.started > 25000) {
          throw new Error('无法建立直连，请检查双方网络');
        }
        if (!active.confirmed && Date.now() - active.started > 120000) throw new Error('连接或核验超时，请重新发起');
        if (active.confirmed && Date.now() - lastProgress > 45000) throw new Error('传输长时间无进度，请重新发起');
        if (active.channel?.readyState === 'open') await data.checkDirect(active.pc);
      }
    }

    function schedule(generation, delay) {
      clearTimeout(timer);
      if (!stopped && generation === epoch) timer = setTimeout(() => void poll(generation), delay);
    }

    async function poll(generation) {
      try {
        const result = await signal('poll');
        if (stopped || generation !== epoch) return;
        if (result.cancelled) {
          remoteCancelled();
          return;
        }
        lastCheck = Date.now();
        await sync(result);
        schedule(generation, active?.confirmed ? 3000 : 1200);
      } catch (error) {
        if (stopped || generation !== epoch) return;
        if (active?.saved && item.automatic) await close(true);
        else if (active?.saved) await stop('已接收并校验，请下载文件');
        else if (active && file && !active.done) peerFailed(active, error);
        else { if (item.automatic) notify(error.message); await stop(error.message); }
      }
    }

    async function beginTransfer(peer) {
      if (peer!==active || !peer?.protocol || peer.confirmed) return;
      $('confirm').disabled = true;
      try {
        await data.checkDirect(peer.pc);
        if (Date.now() - lastCheck > 15000) throw new Error('直传会话已过期');
        if (!file) {
          peer.writer = await WiChatTransferStorage.open(item.size);
          if (peer !== active || stopped) {
            await peer.writer.discard();
            return;
          }
        }
        if (peer !== active || stopped) return;
        peer.confirmed = true;
        $('verify').hidden = true;
        $('meter').hidden = false;
        progress(0);
        showStatus(item.automatic ? '正在开始直连传输…' : '核验通过，等待双方确认后传输…');
        peer.protocol.confirm();
      } catch (error) {
        peerFailed(peer, error);
      }
    }
    $('confirm').onclick = () => void beginTransfer(active);

    $('cancel').onclick = () => {
      if (!stopped && !active?.saved && !active?.done) cancelRequested = true;
      if (file || stopped || !active?.saved) void close();
    };
    $('download').onclick = () => {
      $('download').dataset.started = '1';
      $('cancel').textContent = '已保存，清理并关闭';
      showStatus('下载已发起，浏览器提示下载完成后即可清理');
    };

    async function start() {
      $('verify').hidden = $('meter').hidden = $('result').hidden = $('download').hidden = true;
      $('download').removeAttribute('href');
      delete $('download').dataset.started;
      $('cancel').textContent = '结束直传';
      panel.hidden = false;
      showFile();
      showStatus(invitation ? '正在领取文件…' : '正在发出直连邀请…');
      try {
        if (invitation) {
          const result = await signal('claim');
          if (result.cancelled) {
            remoteCancelled();
            return;
          }
        } else {
          const result = await signal('create', { name: file.name, size: file.size });
          item = result.item;
          publishedAt = Date.now();
        }
        leased = true;
        if (stopped) {
          await signal(cancelRequested ? 'cancel' : 'release').catch(() => {});
          return;
        }
        void poll(++epoch);
      } catch (error) {
        notify(error.message);
        await stop(error.message);
      }
    }

    return { start, close, stop };
  };
})();
