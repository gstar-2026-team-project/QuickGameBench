// What both leaderboards draw their tables with, the solvers' (index.html) and the humans' (humans/), and what the
// homepage (../index.html) formats its scores with. Each page loads it in its head, so ?style=light is set before the
// page is drawn.

// ?style=light picks the light colors, set before the page is drawn so it never flashes dark first.
if (new URLSearchParams(location.search).get("style") === "light") document.documentElement.dataset.style = "light";

// The site's top, the folder above this script's own, so a page anywhere links to the games the same way.
const SITE = new URL("../", document.currentScript.src);

// The mean performance shows to 3 decimal places, and each game's to between 1 and 3.
const decimals = (value) => value.toFixed(3);
const gameDecimals = (value) => value.toFixed(3).replace(/0{1,2}$/, "");

// A performance is red at 0.0, green at 1.0, and yellow between, judged as it shows, to 3 decimals,
// so a value that shows as 1.0 is green.
function scored(td, value) {
  const shown = Number(value.toFixed(3));
  td.classList.add("scored", shown === 0 ? "zero" : shown === 1 ? "full" : "partial");
  return td;
}

function cell(tag, text, className, title) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  if (title) element.title = title;
  return element;
}

// A value, with "-" when there is none.
function valueCell(value, className = "") {
  if (value == null || value === "") return cell("td", "-", `${className} empty`);
  return cell("td", value, className);
}

function linkCell(text, href, className, title) {
  const td = cell("td", "", className, title);
  const link = cell("a", text);
  link.href = href;
  td.append(link);
  return td;
}

// A game's heading links to the game's own page, where it can be played.
function gameHead(game, className, title) {
  const th = cell("th", "", className, title);
  const link = cell("a", game.title);
  link.href = new URL(`games/${encodeURIComponent(game.name)}/`, SITE).href;
  th.append(link);
  return th;
}

// The characters a title needs on its longer line when split between words into two lines as evenly as it can be,
// so a column that wide wraps it onto two lines at most: "Summit Rush" needs 6, for "Summit" over "Rush".
const twoLineChars = (title) => {
  const words = title.split(" ");
  const splits = words.slice(1).map((_, i) => Math.max(words.slice(0, i + 1).join(" ").length, words.slice(i + 1).join(" ").length));
  return splits.length ? Math.min(...splits) : title.length;
};

// The first count columns are kept in place, each sticking right after the ones before it, at whatever widths they take.
function stick(head, count) {
  const place = () => {
    const lefts = [0];
    for (const th of [...head.children].slice(0, count - 1)) lefts.push(lefts.at(-1) + th.getBoundingClientRect().width);
    for (const tr of document.querySelectorAll("tr")) lefts.forEach((left, i) => { tr.children[i].style.left = `${left}px`; });
  };
  place();
  addEventListener("resize", place);
}
