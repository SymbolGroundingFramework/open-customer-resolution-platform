/* OCRP embed widget - optional thin SDK (INT-001 / INT-012).
 *
 * The integration is framework-neutral: partners mostly need the
 * server-to-server handoff API plus a way to open the launch URL. This file
 * is the thinnest possible widget: it renders a button that opens the
 * partner-provided launch URL in a pop-out window.
 *
 * It deliberately does NOT:
 *   - start a microphone or auto-play anything (INT-012);
 *   - embed OCRP in an iframe by default (OCRP sends X-Frame-Options: DENY
 *     and CSP frame-ancestors 'none'; a pop-out window keeps origin
 *     isolation honest until auth/accessibility/origin checks pass);
 *   - carry any credential itself - the launch URL holds the one-time,
 *     short-lived proof issued by the partner's own server call.
 *
 * Usage:
 *   <div id="ocrp-slot"></div>
 *   <script src="/static/embed/ocrp_embed.js"></script>
 *   <script>OCRPEmbed.mount("#ocrp-slot", { launchUrl: "..." });</script>
 */
window.OCRPEmbed = {
  mount(selector, opts) {
    const host = document.querySelector(selector);
    if (!host) throw new Error("OCRP embed: slot not found " + selector);
    if (!opts || !opts.launchUrl) throw new Error("OCRP embed: launchUrl required");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = opts.label || "Continue by voice with OCRP";
    btn.addEventListener("click", () => {
      window.open(opts.launchUrl, "ocrp-handoff",
                  "width=520,height=640,noopener");
    });
    host.appendChild(btn);
    return { button: btn };
  },
};