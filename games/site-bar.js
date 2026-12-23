// The site's bar along the top, drawn the same on every page from this one script: the homepage (../index.html), the
// leaderboards, the exam, the list of games and each game's page (player.js), and the recordings (../recordings/).
// site-bar.css is its look, and both are beside the player, as a game server serves only games/.
//
// A page puts an empty bar where it goes and loads this script right after it, so the bar is drawn before the page first is:
//
//   <header class="top" data-current="leaderboard"></header>
//   <script src="../games/site-bar.js"></script>
//
// data-current marks the page's own link, data-links lists the links it shows, all of them without it and none when it is
// empty, as on the exam, and data-games is where Games leads, the homepage's grid of games without it. Leaderboard leads
// to the homepage's leaderboard. Every link leads to the site this script is on, found from the script's own address, so
// the bar is the same from any page and from another site. A page that draws its bar after this script has run, as
// player.js does, calls siteBar(bar) to draw it again.
(() => {
  "use strict";
  const ROOT = new URL("../", document.currentScript.src);
  const LOGO = `<svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#6ea2ff"/><path d="M6.9 7.5v17l11.8-8.5zM15.4 7.5v17l11.8-8.5z" fill="#12141c"/></svg>`;
  const LINKS = [["leaderboard", "Leaderboard", "#leaderboard"], ["games", "Games", "#games"]];
  // On the homepage, its own sections, so following one scrolls the page rather than loading it again without its query.
  const home = location.origin === ROOT.origin && [ROOT.pathname, `${ROOT.pathname}index.html`].includes(location.pathname);
  const to = path => home && path.startsWith("#") ? path : new URL(path, ROOT).href;

  window.siteBar = bar => {
    const shown = (bar.dataset.links ?? LINKS.map(([name]) => name).join(" ")).split(" ");
    const inner = Object.assign(document.createElement("div"), { className: "bar" });
    inner.append(Object.assign(document.createElement("a"), { className: "brand", href: ROOT.href, innerHTML: `${LOGO}QuickGameBench` }));
    const links = LINKS.filter(([name]) => shown.includes(name)).map(([name, label, path]) => {
      const link = Object.assign(document.createElement("a"), { href: (name === "games" && bar.dataset.games) || to(path), textContent: label });
      if (name === bar.dataset.current) link.setAttribute("aria-current", "page");
      return link;
    });
    if (links.length) {
      const nav = document.createElement("nav");
      nav.append(...links);
      inner.append(nav);
    }
    bar.replaceChildren(inner);
  };
  for (const bar of document.querySelectorAll(".top:empty")) window.siteBar(bar);
})();
