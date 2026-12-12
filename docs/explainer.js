// "How to use": steps through real screenshots of the app in a phone frame, with a marker where to tap.
(() => {
  const stage = document.querySelector("#how .howto-phone");
  const buttons = [...document.querySelectorAll("#how .steps button")];
  const playButton = document.querySelector("#how [data-do=play]");

  // Each step: the screen before, where to tap (points on the app's 390 x 763 area), and the screen after.
  const STEPS = [
    { before: "howto-start", tap: [195, 68], after: "howto-results" },
    { before: "howto-results", tap: [354, 517], after: "howto-saved" },
    { before: "howto-start", tap: [306, 153], after: "howto-arrivals" },
    { before: "nearby", tap: [243, 735], after: "map" },
    { before: "howto-arrivals", after: "howto-arrivals", hint: true },
  ];

  const phone = document.querySelector(".hero .phone").cloneNode(true);
  const image = phone.querySelector("img");
  image.removeAttribute("id");
  const view = document.createElement("div");
  view.className = "view";
  image.replaceWith(view);
  view.append(image);
  view.insertAdjacentHTML("beforeend", `<span class="tap" hidden></span>
    <div class="hint" hidden><b>In Safari on iPhone</b><span>1. Tap Share</span><span>2. Tap "Add to Home Screen"</span></div>`);
  stage.append(phone);
  const tap = view.querySelector(".tap");
  const hint = view.querySelector(".hint");

  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  let step = 0;
  let playing = !still.matches;
  let visible = false;
  let timers = [];

  let shown = "";
  const show = (name) => {
    shown = name;
    image.src = shotUrl(name);
    image.alt = `App screen: ${buttons[step].querySelector("b").textContent}`;
  };
  window.addEventListener("themeshots", () => { if (shown) image.src = shotUrl(shown); });
  const markAt = (point) => {
    tap.hidden = !point;
    if (!point) return;
    tap.style.left = `${(point[0] / 390) * 100}%`;
    tap.style.top = `${(point[1] / 763) * 100}%`;
  };

  function go(next) {
    timers.forEach(clearTimeout);
    timers = [];
    step = (next + STEPS.length) % STEPS.length;
    const { before, tap: point, after, hint: showHint } = STEPS[step];
    buttons.forEach((b, i) => b.setAttribute("aria-current", i === step ? "step" : "false"));
    show(before);
    markAt(null);
    hint.hidden = !showHint;
    if (!playing || !visible) {             // paused: show where to tap and stay there
      markAt(point);
      return;
    }
    const later = (ms, fn) => timers.push(setTimeout(fn, ms));
    later(500, () => markAt(point));
    later(1800, () => { markAt(null); show(after); });
    later(4200, () => go(step + 1));
  }

  function setPlaying(value) {
    playing = value;
    playButton.textContent = playing ? "Pause" : "Play";
    go(step);
  }

  buttons.forEach((button, i) => button.addEventListener("click", () => go(i)));
  document.querySelector("#how [data-do=back]").addEventListener("click", () => go(step - 1));
  document.querySelector("#how [data-do=next]").addEventListener("click", () => go(step + 1));
  playButton.addEventListener("click", () => setPlaying(!playing));
  still.addEventListener("change", () => setPlaying(!still.matches));

  // Run only while the section is on screen.
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    go(step);
  }, { threshold: 0.35 }).observe(stage);
  playButton.textContent = playing ? "Pause" : "Play";
  document.querySelector("#how .controls").hidden = false;
})();
