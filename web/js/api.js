async function callBackend(name, ...args) {
  if (!window.eel || typeof window.eel[name] !== 'function') {
    throw new Error(`后端接口不存在：${name}`);
  }
  return await window.eel[name](...args)();
}

window.callBackend = callBackend;
window.Api = {
  async call(name, ...args) {
    const res = await callBackend(name, ...args);
    if (!res || typeof res !== 'object') {
      return { ok: false, data: null, message: '后端返回格式异常', error: 'BAD_RESPONSE' };
    }
    return res;
  }
};
