// ?username=<name> names the person playing, on every page of the site, as ?username=name on
// https://quickgamebench.com/games/balloon-guard/?username=name does: every link to another of the site's pages keeps it,
// so the player sends the name with each game (player.js), and the humans' leaderboard, the panel's, shows the name.
// Every page loads this script: the home page, the games and the leaderboards, which player.js loads for the games.
(() => {
  "use strict";
  const username = new URLSearchParams(location.search).get("username");
  if (!username) return;
  // Added to a link just before it is followed or copied, so the links a page draws later, such as the list of games, keep it too.
  const keep = event => {
    const link = event.target.closest?.("a[href]");
    if (!link) return;
    const url = new URL(link.href);
    if (url.origin !== location.origin || url.searchParams.has("username")) return;
    url.searchParams.set("username", username);
    link.href = url.href;
  };
  addEventListener("pointerdown", keep, true);
  addEventListener("click", keep, true);
})();
