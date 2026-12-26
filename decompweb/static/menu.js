// The number keys follow the numbered menu links, like the shortcuts on a CD menu.
// Ignored while typing, and with a modifier key held.
document.addEventListener('keydown', (e) => {
  if (document.documentElement.classList.contains('playing')) return; // the keys are the game's
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.defaultPrevented) return;
  if (e.target.closest('input, textarea, select, [contenteditable], .city, [role="img"][tabindex], svg[tabindex]')) return;
  const link = document.querySelector(`.tabs a[data-key="${CSS.escape(e.key)}"]`);
  if (!link || link.getAttribute('aria-current') === 'page') return;
  e.preventDefault();
  link.click();
});

// The Menu button of small screens, and the account menu. Escape or a click elsewhere closes them.
(function () {
  const open = document.querySelector('.menu-open');
  const account = document.querySelector('details.account');
  const setMenu = (on) => open.setAttribute('aria-expanded', on);
  open.addEventListener('click', () => setMenu(open.getAttribute('aria-expanded') !== 'true'));
  document.addEventListener('click', (e) => {
    if (!e.target.closest('.menu-open, .tabs')) setMenu(false);
    if (account && !account.contains(e.target)) account.open = false;
  });
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    if (account && account.open) { account.open = false; account.querySelector('summary').focus(); }
    if (open.getAttribute('aria-expanded') === 'true') { setMenu(false); open.focus(); }
  });
})();
