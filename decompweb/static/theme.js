// The light/dark button. Without a choice the site follows the system. A choice that differs from the
// system is kept in a cookie, so the server already sends the page in the right mode; choosing what
// the system has removes the cookie, and the site follows the system again.
(function () {
  const button = document.querySelector('.theme');
  const system = matchMedia('(prefers-color-scheme: dark)');
  const chosen = () => (document.cookie.match(/(?:^|; )theme=(light|dark)(?:;|$)/) || [])[1];
  const isDark = () => (chosen() ? chosen() === 'dark' : system.matches);

  function show() {
    const media = { dark: 'all', light: 'not all' }[chosen()] || '(prefers-color-scheme: dark)';
    document.querySelectorAll('link[data-dark]').forEach((link) => { link.media = media; });
    button.dataset.to = isDark() ? 'light' : 'dark';
    button.title = isDark() ? 'Light mode' : 'Dark mode';
    button.setAttribute('aria-label', `Switch to ${button.dataset.to} mode`);
    button.hidden = false;
  }

  button.addEventListener('click', () => {
    const next = isDark() ? 'light' : 'dark';
    const same = (next === 'dark') === system.matches;
    const secure = location.protocol === 'https:' ? '; secure' : '';
    document.cookie = `theme=${same ? '' : next}; path=/; max-age=${same ? 0 : 31536000}; samesite=lax${secure}`;
    show();
  });
  system.addEventListener('change', show);
  addEventListener('pageshow', show); // another page may have changed it before the back button
  show();
})();
