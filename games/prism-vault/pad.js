const PrismPad = (() => {
  const buttons = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", " "].map(
    (key, i) => ({ key, x: 12 + i * 150, w: 144 }),
  );
  function keyAt(point) {
    if (!point || point[1] < 648 || point[1] >= 752) return null;
    return (
      buttons.find((b) => point[0] >= b.x && point[0] < b.x + b.w)?.key || null
    );
  }
  function bind(canvas, send, onContact) {
    return bindGamePad(canvas, send, keyAt, onContact);
  }
  return { buttons, keyAt, bind };
})();
if (typeof module !== "undefined") module.exports = PrismPad;
