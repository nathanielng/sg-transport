// The public copy's note under the header, and the window where visitors add their OneMap login. api.js keeps the login.
(() => {
  const site = globalThis.publicSite, REPO = "https://github.com/nathanielng/sg-transport", CLOSED = "publicNoteClosed";
  const link = (url, text) => `<a href="${url}" target="_blank" rel="noopener noreferrer">${text}</a>`;
  // Another page that holds this one, in a frame or as the window that opened it, could read what is typed here
  const heldByAnother = () => { try { return window.top !== window || !!window.opener; } catch (e) { return true; } };

  const dialog = document.createElement("dialog");
  dialog.id = "public-keys";
  dialog.setAttribute("aria-labelledby", "public-title");
  dialog.innerHTML = `
    <div class="public-top"><h2 id="public-title">Your own keys</h2><button type="button" class="public-x" data-close aria-label="Close">✕</button></div>
    <p>This public copy has no server and no keys of its own. Bus stops, routes, the MRT map, schools and estimated journeys work without any.</p>
    <h3>OneMap login</h3>
    <p>Adds postal code and address search, journeys by timetable with fares, and driving times.</p>
    <div id="public-in" hidden><p><b>OneMap is on.</b> It goes off when you close or reload this page, or open the other finder.</p><button type="button" id="public-out">Sign out</button></div>
    <div id="public-held" hidden><p>Another page opened this one, so it could see what you type. Open this site in a tab of its own to sign in.</p></div>
    <form id="public-form" autocomplete="off">
      <label>OneMap email <input id="public-email" type="email" autocomplete="off" autocapitalize="off" spellcheck="false" /></label>
      <label>OneMap password <input id="public-password" type="password" autocomplete="off" /></label>
      <button type="submit">Turn on OneMap</button>
    </form>
    <div id="public-say" role="status"></div>
    <details id="public-token-box"><summary>Use a token instead of your password</summary>
      <p>A token works for three days and doesn't show your password to this page. Run this on your computer, with your own email and password, and paste the <code>access_token</code> it prints.</p>
      <pre>curl https://www.onemap.gov.sg/api/auth/post/getToken \\
  -H "Content-Type: application/json" \\
  -d '{"email": "YOUR EMAIL", "password": "YOUR PASSWORD"}'</pre>
      <form id="public-token-form" autocomplete="off"><label>OneMap token <input id="public-token" type="password" autocomplete="off" /></label><button type="submit">Use this token</button></form>
    </details>
    <details id="public-how"><summary>How to get a OneMap login (free)</summary>
      <ol><li>Fill in the form on ${link("https://www.onemap.gov.sg/apidocs/register", "OneMap's registration page")}. Use a password that you use nowhere else.</li>
        <li>Follow the steps in the email that OneMap sends you.</li><li>Come back here and enter that email and password.</li></ol></details>
    <details id="public-safe"><summary>Where your login goes</summary>
      <ul><li>Your browser sends it straight to OneMap (onemap.gov.sg), which gives back a token. Nobody else gets it, the makers of this site included.</li>
        <li>The password is not kept. The token stays in this page's memory, and is gone when you close or reload the page.</li>
        <li>Neither is put in the browser's storage, in cookies or in the address. If your browser offers to save the password, that is up to you.</li>
        <li>The page's security policy lets it send requests to this site and OneMap only, and get map pictures from OpenStreetMap. You can read ${link(`${REPO}/tree/main/public-site`, "its code")}.</li></ul></details>
    <h3>LTA key</h3>
    <p>Live bus times, bus positions, crowd levels and service alerts need an LTA DataMall key, and LTA takes no requests from pages on other sites. So a key can't work here, and this page doesn't ask for one.</p>
    <details id="public-lta"><summary>How to get live bus times</summary>
      <ol><li>Ask for a free key on ${link("https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html", "LTA DataMall")}. It comes by email.</li>
        <li>Run the app on your own computer, ${link(`${REPO}#option-1-run-it-on-your-computer`, "as described here")}. It needs Python and nothing else.</li>
        <li>Put the key in the <code>.env</code> file there. Your OneMap login can go in it too.</li></ol></details>`;

  const note = document.createElement("div");
  note.id = "public-note";
  const $ = (id) => dialog.querySelector(`#${id}`);
  const say = (text, bad = false) => { $("public-say").textContent = text; $("public-say").classList.toggle("bad", bad); };
  const closed = () => { try { return localStorage.getItem(CLOSED) === "yes"; } catch (e) { return false; } };

  function paint() {
    const on = site.signedIn(), ended = site.ended(), held = heldByAnother();
    $("public-in").hidden = !on;
    $("public-held").hidden = on || !held;
    $("public-form").hidden = $("public-token-box").hidden = on || held;
    keys.textContent = on ? "Keys ✓" : "Keys";
    keys.title = on ? "Your own keys: OneMap is on" : "Your own keys";
    keys.classList.toggle("on", on);
    note.hidden = on || (closed() && !ended);
    note.innerHTML = `<span>${ended || "No live bus times on this public copy. Add your OneMap login to search by address."}</span>
      <button type="button" class="public-link" data-public-keys>${ended ? "Sign in" : "Add or get keys"}</button><button type="button" class="public-x" data-note-close aria-label="Close this note">✕</button>`;
  }
  function open(part) {
    say("");
    paint();
    dialog.querySelectorAll("details").forEach((d) => (d.open = d.id === part));
    if (dialog.open) return;
    if (dialog.showModal) dialog.showModal(); else dialog.setAttribute("open", "");
  }
  function close() {
    $("public-email").value = $("public-password").value = $("public-token").value = "";
    if (dialog.close) dialog.close(); else dialog.removeAttribute("open");
  }
  // One sign-in at a time. The boxes are emptied before the answer comes, so that a password is on the page no longer than it must be.
  let busy = false;
  async function trying(send) {
    if (busy || heldByAnother()) return;
    busy = true;
    say("Asking OneMap…");
    try { await send(); say("OneMap is on."); } catch (e) {
      say(e.status === 502 ? "OneMap couldn't be reached from this page. Check your connection and try again." : e.message, true);
    } finally { busy = false; paint(); }
  }
  $("public-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const email = $("public-email").value.trim(), password = $("public-password").value;
    if (!email || !password) return say("Enter both your OneMap email and password.", true);
    $("public-password").value = "";
    trying(() => site.signIn(email, password));
  });
  $("public-token-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = $("public-token").value;
    $("public-token").value = "";
    if (text.trim()) trying(() => site.useToken(text)); else say("Paste a token first.", true);
  });
  $("public-out").addEventListener("click", () => { site.signOut(); say("Signed out."); });
  dialog.addEventListener("click", (e) => { if (e.target === dialog || e.target.closest("[data-close]")) close(); });
  dialog.addEventListener("cancel", (e) => { e.preventDefault(); close(); });

  const keys = document.createElement("button");
  keys.type = "button";
  keys.id = "public-button";
  keys.dataset.publicKeys = "";
  // Caught on the way down, as map popups keep clicks to themselves
  document.addEventListener("click", (e) => {
    const wanted = e.target.closest && e.target.closest("[data-public-keys]");
    if (wanted) { e.preventDefault(); e.stopPropagation(); open(/live/.test(wanted.textContent) ? "public-lta" : ""); }
    if (e.target.closest && e.target.closest("[data-note-close]")) {
      try { localStorage.setItem(CLOSED, "yes"); } catch (err) { /* for this visit only */ }
      note.hidden = true;
    }
  }, true);
  window.addEventListener("onemap-login", paint);
  window.addEventListener("pagehide", close);                  // a page kept for the Back button must not keep what was typed

  const header = document.querySelector("header"), buttons = header.querySelector(".header-buttons") || header;
  buttons.insertBefore(keys, buttons === header ? buttons.lastElementChild : buttons.firstChild);
  header.after(note);
  document.body.append(dialog);
  const made = document.querySelector('meta[name="bus-data"]'), home = document.getElementById("panel-favorites");
  if (made && home) home.insertAdjacentHTML("beforeend", `<p class="public-credit">Contains information from LTA DataMall accessed on ${made.content}, made available under the terms of the ${link("https://data.gov.sg/open-data-licence", "Singapore Open Data Licence")}. Not an LTA or OneMap site.</p>`);
  paint();
})();
