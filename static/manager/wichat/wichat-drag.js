(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.WiChatDrag = api;
})(typeof globalThis === 'object' ? globalThis : this, function () {
  function create(onMove, onCommit) {
    let start = null;
    let suppressClick = false;
    return {
      begin(x, y, left, top) { start = { x, y, left, top, moved: false }; },
      move(x, y, maxX, maxY, width, height) {
        if (!start) return false;
        const dx = x - start.x, dy = y - start.y;
        if (Math.abs(dx) + Math.abs(dy) > 5) start.moved = true;
        if (start.moved) onMove(Math.max(0, Math.min(maxX - width, start.left + dx)), Math.max(0, Math.min(maxY - height, start.top + dy)));
        return start.moved;
      },
      end() {
        const moved = Boolean(start?.moved);
        if (moved) { suppressClick = true; onCommit(); setTimeout(() => { suppressClick = false; }, 0); }
        start = null;
        return moved;
      },
      shouldOpen() {
        if (!suppressClick) return true;
        suppressClick = false;
        return false;
      },
    };
  }
  return { create };
});
