(() => {
  function showProgress({anchor, label}) {
    if (!anchor?.parentElement) return null;
    const row = document.createElement('div');
    row.className = 'manager-upload-progress';
    const name = document.createElement('span');
    name.className = 'manager-upload-name';
    name.textContent = name.title = label;
    const status = document.createElement('span');
    status.className = 'manager-upload-status';
    status.textContent = '准备上传…';
    const bar = document.createElement('progress');
    bar.max = 100;
    bar.setAttribute('aria-label', label + '上传进度');
    row.append(name, status, bar);
    anchor.before(row);
    return {row, status, bar};
  }

  // Keep the normal fetch response path, including response decryption and session checks.
  window.managerUploadRequest = (request, body, progress) => new Promise((resolve, reject) => {
    const {signal} = request;
    const abortError = () => signal.reason ?? new DOMException('上传已取消', 'AbortError');
    if (signal.aborted) { reject(abortError()); return; }
    const xhr = new XMLHttpRequest();
    const ui = showProgress(progress);
    const abort = () => xhr.abort();
    let stream;
    let offset = 0;
    const removeProgress = () => ui?.row.remove();
    const cleanup = () => {
      removeProgress();
      signal.removeEventListener('abort', abort);
    };
    const fail = error => {
      cleanup();
      if (stream) stream.error(error);
      else reject(error);
    };
    const makeResponse = body => {
      const headers = new Headers();
      for (const line of xhr.getAllResponseHeaders().trim().split(/[\r\n]+/)) {
        const separator = line.indexOf(':');
        if (separator > 0) headers.append(line.slice(0, separator), line.slice(separator + 1).trim());
      }
      const response = new Response([204, 205, 304].includes(xhr.status) ? null : body,
        {status: xhr.status, statusText: xhr.statusText, headers});
      Object.defineProperty(response, 'url', {value: xhr.responseURL});
      return response;
    };
    const readChunk = () => {
      const chunk = xhr.responseText.slice(offset);
      offset += chunk.length;
      if (chunk) stream.enqueue(chunk);
    };

    xhr.upload.onprogress = event => {
      if (!ui) return;
      if (event.lengthComputable && event.total > 0) {
        const percent = Math.floor(100 * event.loaded / event.total);
        ui.bar.value = percent;
        ui.status.textContent = `正在上传 ${percent}%`;
      } else ui.status.textContent = '正在上传…';
    };
    xhr.upload.onload = () => {
      if (!ui) return;
      ui.bar.value = 100;
      ui.bar.setAttribute('aria-valuetext', '传输完成，等待服务器处理');
      ui.status.textContent = '传输完成，等待服务器处理…';
    };
    xhr.onreadystatechange = () => {
      if (xhr.readyState !== XMLHttpRequest.HEADERS_RECEIVED || xhr.status < 200 || xhr.status >= 300) return;
      if (!/^text\/event-stream(?:;|$)/i.test(xhr.getResponseHeader('Content-Type') || '')) return;
      const body = new ReadableStream({
        start(controller) { stream = controller; },
        cancel() { stream = null; xhr.abort(); }
      });
      removeProgress();
      resolve(makeResponse(body.pipeThrough(new TextEncoderStream())));
    };
    xhr.onprogress = () => { if (stream) readChunk(); };
    xhr.onload = () => {
      cleanup();
      if (stream) { readChunk(); stream.close(); }
      else resolve(makeResponse(xhr.responseText));
    };
    xhr.onerror = () => fail(new TypeError('无法连接服务器，请检查网络、服务状态后重试。'));
    xhr.onabort = () => fail(abortError());

    try {
      xhr.open(request.method, request.url);
      xhr.withCredentials = request.credentials === 'include';
      // XHR serializes the original FormData with its own multipart boundary.
      request.headers.forEach((value, key) => {
        if (key !== 'content-type' || typeof body === 'string') xhr.setRequestHeader(key, value);
      });
      signal.addEventListener('abort', abort, {once: true});
      xhr.send(body);
    } catch (error) { fail(error); }
  });
})();
