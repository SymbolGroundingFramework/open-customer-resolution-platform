/* OCRP handoff launch page (INT-001/INT-012).
 *
 * Flow: the partner chatbot server created the handoff and received a
 * one-time launch proof. This page redeems it, then - if identity was
 * established - attaches the conversation to a case. If identity was NOT
 * established the customer must authenticate with OCRP itself first
 * (INT-005): a partner's "verified" flag proves nothing here.
 *
 * No microphone is started from this page (INT-012). Voice starts only from
 * the portal after the browser capability probe reports real support.
 */
(async () => {
  const q = new URLSearchParams(location.search);
  const id = q.get("handoff");
  const token = q.get("token");
  const out = document.getElementById("out");
  const portal = document.getElementById("portal");
  const say = (msg) => { out.textContent = msg; };
  if (!id || !token) { say("This launch link is missing its handoff or token."); return; }
  try {
    const r = await fetch(`/v1/integrations/handoffs/${encodeURIComponent(id)}/redeem`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: token }),
    });
    const j = await r.json();
    if (!r.ok) {
      say(`Handoff could not be redeemed (${j.error}). ${j.detail || ""}`);
      portal.hidden = false;
      return;
    }
    if (j.requires_auth) {
      say("Your identity is not established yet. Sign in at the OCRP portal, "
          + "then return here or attach the conversation from your case view. "
          + "The handoff stays open until its launch window expires.");
      portal.hidden = false;
      return;
    }
    const a = await fetch(`/v1/integrations/handoffs/${encodeURIComponent(id)}/attach`, {
      method: "POST",
      headers: { "Content-Type": "application/json",
                 "Authorization": "Bearer " + j.assertion },
      body: JSON.stringify({}),
    });
    const aj = await a.json();
    if (a.ok) {
      say(`Connected. Case ${aj.case_id} is ready. Imported context is stored as `
          + "reported claims - never as verified facts.");
      if (j.target_channel === "voice") {
        say(out.textContent + "\n" + (j.voice_note || ""));
      }
      portal.hidden = false;
    } else {
      say(`Redeemed, but attaching failed (${aj.error}). ${aj.detail || ""}`);
      portal.hidden = false;
    }
  } catch (e) {
    say("Launch failed: " + e);
    portal.hidden = false;
  }
})();