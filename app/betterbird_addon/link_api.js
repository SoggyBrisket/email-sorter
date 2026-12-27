/* The HTTPS part of the link to the Email Sorter app that a normal add-on cannot do itself.
   The app makes its own certificate at every start. No authority knows it, so Betterbird refuses the connection unless it is told to accept it. This file can
   do that for one certificate, on 127.0.0.1, on one port, until Betterbird closes (nothing is written to the profile). Every other connection, your mail servers
   included, is checked as always. Accepting it is not yet trusting it: sign.js uses the link only when the other side proves that it knows
   the pairing code and that this very certificate is its own. */
"use strict";
var sorterLink = class extends ExtensionCommon.ExtensionAPI {
  onShutdown() { for (const port of (this.accepted || new Map()).keys()) this.drop(port); }

  drop(port) { Cc["@mozilla.org/security/certoverride;1"].getService(Ci.nsICertOverrideService).clearValidityOverride("127.0.0.1", port, {}); }

  /* One GET to 127.0.0.1, without cookies, cache or a window that asks anything. Never fails: {cert, text}, each possibly empty. */
  get(scheme, port, ms) {
    return new Promise(resolve => {
      const ch = Services.io.newChannel(`${scheme}://127.0.0.1:${port}/api/ingest/hello`, null, null, null, Services.scriptSecurityManager.getSystemPrincipal(), null,
        Ci.nsILoadInfo.SEC_ALLOW_CROSS_ORIGIN_SEC_CONTEXT_IS_NULL, Ci.nsIContentPolicy.TYPE_OTHER);
      ch.loadFlags |= Ci.nsIRequest.LOAD_ANONYMOUS | Ci.nsIRequest.LOAD_BYPASS_CACHE | Ci.nsIRequest.INHIBIT_CACHING;
      ch.QueryInterface(Ci.nsIHttpChannel).redirectionLimit = 0;
      let text = "";
      const timer = Cc["@mozilla.org/timer;1"].createInstance(Ci.nsITimer);
      timer.initWithCallback(() => ch.cancel(0x804b000e), ms, Ci.nsITimer.TYPE_ONE_SHOT);   // NS_ERROR_NET_TIMEOUT
      ch.asyncOpen({
        QueryInterface: ChromeUtils.generateQI(["nsIStreamListener", "nsIRequestObserver"]),
        onStartRequest() {},
        onDataAvailable(req, stream, offset, count) {
          const s = Cc["@mozilla.org/scriptableinputstream;1"].createInstance(Ci.nsIScriptableInputStream);
          s.init(stream);
          text += s.readBytes(count);
          if (text.length > 4000) ch.cancel(0x804b000e);
        },
        onStopRequest() {
          timer.cancel();
          let cert = null;
          try { cert = ch.securityInfo && ch.securityInfo.QueryInterface(Ci.nsITransportSecurityInfo).serverCert; } catch (e) {}
          resolve({ cert, text });
        },
      });
    });
  }

  getAPI() {
    const seen = new Map(), accepted = this.accepted = new Map();   // port -> the certificate last found there; port -> fingerprint accepted
    const print = cert => cert.sha256Fingerprint.replace(/:/g, "").toLowerCase();
    return { sorterLink: {
      look: async port => {
        const { cert } = await this.get("https", port, 3000);
        if (cert) {
          if (cert.commonName !== "Email Sorter on this computer") return null;
          seen.set(port, cert);
          return { fp: print(cert) };
        }
        let j = null;
        try { j = JSON.parse((await this.get("http", port, 1000)).text); } catch (e) {}
        return j && j.app === "email-sorter" && !j.https ? { old: true } : null;
      },
      accept: async (port, fp) => {
        const cert = seen.get(port);
        if (!cert || print(cert) !== fp) return false;
        if (accepted.get(port) === fp) return true;
        Cc["@mozilla.org/security/certoverride;1"].getService(Ci.nsICertOverrideService).rememberValidityOverride("127.0.0.1", port, {}, cert, true);   // true: until Betterbird closes
        accepted.set(port, fp);
        return true;
      },
      forget: async port => { if (accepted.delete(port)) this.drop(port); },
    } };
  }
};
