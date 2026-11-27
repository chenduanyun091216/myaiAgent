async function animateManagerCardDelete(row, {collapse = true, particleTarget = null, particleDuration = 662.5, collapseGap = 0} = {}) {
  if (!row?.animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const rect = row.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const targetRect = particleTarget?.getBoundingClientRect?.();
  const particles = targetRect?.width && targetRect?.height ? targetRect : rect;
  const overlay = document.createElement('div');
  overlay.setAttribute('aria-hidden', 'true');
  overlay.style.cssText = 'position:fixed;inset:0;z-index:1500;overflow:hidden;pointer-events:none';
  const animations = [];
  try {
    const colors = ['#ff1744', '#ff6d00', '#ffea00', '#00e676', '#00e5ff', '#2979ff', '#d500f9'];
    const overlayRoot = typeof row.closest === 'function' ? (row.closest('dialog[open], [popover]:popover-open') || document.body) : document.body;
    const origin = overlayRoot === document.body ? {left: 0, top: 0} : (overlayRoot.getBoundingClientRect?.() || {left: 0, top: 0});
    if (overlayRoot !== document.body) overlay.style.position = 'absolute';
    overlayRoot.append(overlay);
    for (let column = 0; column < 28; column++) {
      for (let line = 0; line < 6; line++) {
        const particle = document.createElement('span');
        const largeParticle = (column + line * 3) % 11 === 0;
        const size = (largeParticle ? 8.5 : 2.5) + Math.random() * 2.5;
        const x = particles.left - origin.left + (column + Math.random()) * particles.width / 28;
        const y = particles.top - origin.top + (line + Math.random()) * particles.height / 6;
        const color = colors[(column + line * 3) % colors.length];
        particle.style.cssText = `position:absolute;left:${x}px;top:${y}px;width:${size}px;height:${size}px;border-radius:50%;background:${color};box-shadow:0 0 3px ${color}`;
        overlay.append(particle);
        animations.push(particle.animate([
          {opacity: 0, transform: 'translate(0,0) scale(1)'},
          {opacity: 1, offset: .12},
          {opacity: 0, transform: `translate(${40 + Math.random() * 100}px,${-60 + Math.random() * 95}px) scale(.1)`},
        ], {duration: particleDuration, delay: column * 12.5, easing: 'cubic-bezier(.2,.6,.4,1)', fill: 'both'}));
      }
    }
    // Keep the entire feather outside the row at both ends of the sweep.
    const mask = {
      maskImage: 'linear-gradient(to right, transparent 40%, black 60%)',
      maskSize: '250% 100%',
      maskRepeat: 'no-repeat',
    };
    animations.push(row.animate([
      {...mask, maskPosition: '100% 0', opacity: 1},
      {...mask, maskPosition: '0% 0', opacity: 0},
    ], {duration: 475, easing: 'ease-in', fill: 'forwards'}));
    if (collapse) animations.push(row.animate([
      {height: `${rect.height}px`, minHeight: `${rect.height}px`},
      {height: '0px', minHeight: '0px', paddingTop: '0px', paddingBottom: '0px', marginTop: '0px', marginBottom: `${-collapseGap}px`, borderTopWidth: '0px', borderBottomWidth: '0px'},
    ], {duration: 350, delay: 475, easing: 'cubic-bezier(.4,0,.2,1)', fill: 'forwards'}));
    await Promise.allSettled(animations.map(animation => animation.finished));
  } catch (_) {
    // A visual effect must not prevent a successful deletion from completing.
  } finally {
    overlay.remove();
    animations.forEach(animation => animation.cancel());
  }
}
