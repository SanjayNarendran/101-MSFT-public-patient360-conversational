// The rail of #/changes and #/rules keeps every section heading and its foot line in view: an open section's list gets
// the room that is left and scrolls inside it, with a hairline under it while more rows are below. The rail is the
// shell's, so the views switch this on while they are mounted (the cw-fit class) and off again when they leave.

/** Fit the rail; returns the function that undoes it. */
export function fitRail(rail: HTMLElement): () => void {
  rail.classList.add('cw-fit');
  let frame = 0;
  const update = () => {
    frame = 0;
    for (const body of rail.querySelectorAll<HTMLElement>('.sx-body > div')) {
      const open = !!body.closest('.sx.open');
      const more = open && body.scrollHeight - body.scrollTop - body.clientHeight > 2;
      if (body.classList.contains('more') !== more) body.classList.toggle('more', more);
    }
  };
  const soon = () => { if (!frame) frame = requestAnimationFrame(update); };
  const onScroll = (e: Event) => { if ((e.target as Element | null)?.matches?.('.sx-body > div')) soon(); };
  rail.addEventListener('scroll', onScroll, true);
  rail.addEventListener('transitionend', soon, true);
  const ro = new ResizeObserver(soon);
  ro.observe(rail);
  const mo = new MutationObserver((list) => {
    if (list.some((m) => m.type === 'childList' || (m.target as Element).classList?.contains('sx'))) soon();
  });
  mo.observe(rail, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
  soon();
  return () => {
    cancelAnimationFrame(frame);
    rail.classList.remove('cw-fit');
    rail.removeEventListener('scroll', onScroll, true);
    rail.removeEventListener('transitionend', soon, true);
    ro.disconnect();
    mo.disconnect();
    for (const b of rail.querySelectorAll('.sx-body > div.more')) b.classList.remove('more');
  };
}
