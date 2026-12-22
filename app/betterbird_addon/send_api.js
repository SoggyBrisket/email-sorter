/* The one thing Betterbird's add-on tools cannot do: send an email that is already finished, without opening a write window.
   It uses the function Betterbird itself uses for calendar invitations (nsIMsgSend.sendMessageFile): Betterbird sends the file through the account's
   own server and login, and puts the copy in Sent. The Bcc line stays in the Sent copy only; Betterbird takes it out of what it sends.
   This file can do nothing else: one function, one message, only from an address Betterbird has. */
"use strict";
var sorterSend = class extends ExtensionCommon.ExtensionAPI {
  getAPI() {
    const load = (now, old, name) => { try { return ChromeUtils.importESModule(now)[name]; } catch (e) { return ChromeUtils.import(old)[name]; } };   // second one: Betterbird 115
    const MailServices = load("resource:///modules/MailServices.sys.mjs", "resource:///modules/MailServices.jsm", "MailServices");
    const setTimeout = load("resource://gre/modules/Timer.sys.mjs", "resource://gre/modules/Timer.jsm", "setTimeout");
    const { ExtensionError } = ExtensionUtils;
    const files = typeof IOUtils === "undefined" ? Cu.getGlobalForObject(ExtensionCommon).IOUtils : IOUtils;   // not every version has it at hand here
    const fail = text => { throw new ExtensionError(text); };
    const ADDR = /^[^\s@<>",;:\\()\[\]]+@[^\s@<>",;:\\()\[\]]+$/;
    async function send(mail, bytes) {
      const identity = MailServices.accounts.allIdentities.find(i => i.key === mail.identityId);
      if (!identity || (identity.email || "").toLowerCase() !== mail.from.toLowerCase()) fail("Betterbird has no sender address " + mail.from + ".");
      const all = [...mail.to, ...mail.cc, ...mail.bcc];
      if (!all.length || !all.every(a => ADDR.test(a))) fail("A recipient is not a plain address.");
      if (Services.io.offline) fail("Betterbird is in offline mode (File > Offline).");
      const data = new Uint8Array(bytes);
      // the message has to say the same as the envelope: a Bcc line exactly when there are Bcc recipients, or Betterbird would not take it out
      let end = 0; while (end < data.length && !(data[end] === 13 && data[end + 1] === 10 && data[end + 2] === 13 && data[end + 3] === 10)) end++;
      if (end > 60000 || end >= data.length) fail("The message has no proper top part.");
      const top = String.fromCharCode.apply(null, data.subarray(0, end + 2));
      if (/^Bcc:/im.test(top) !== mail.bcc.length > 0 || (top.match(/^Bcc:/gim) || []).length > 1 || (mail.bcc.length && !/^Bcc: /m.test(top))) fail("The message and its recipients do not match.");
      if (!top.includes("\r\nMessage-ID: " + mail.messageId + "\r\n") && !top.startsWith("Message-ID: " + mail.messageId + "\r\n")) fail("The message is not the one that was announced.");

      const account = MailServices.accounts.accounts.find(a => a.identities.some(i => i.key === identity.key));
      const fields = Cc["@mozilla.org/messengercompose/composefields;1"].createInstance(Ci.nsIMsgCompFields);
      fields.from = identity.email; fields.to = mail.to.join(", "); fields.cc = mail.cc.join(", "); fields.bcc = mail.bcc.join(", ");
      fields.messageId = mail.messageId; fields.DSN = mail.dsn;
      const file = Services.dirsvc.get("TmpD", Ci.nsIFile);
      file.append("email-sorter.eml"); file.createUnique(Ci.nsIFile.NORMAL_FILE_TYPE, 0o600);
      await files.write(file.path, data);

      const sender = Cc["@mozilla.org/messengercompose/send;1"].createInstance(Ci.nsIMsgSend);
      return new Promise((resolve, reject) => {
        let settled = false;
        const no = text => { if (!settled) { settled = true; reject(new ExtensionError(text)); } };
        const yes = () => { if (!settled) { settled = true; resolve({ sent: true }); } };
        const listener = {
          QueryInterface: ChromeUtils.generateQI(["nsIMsgSendListener"]),
          onStartSending() {}, onProgress() {}, onSendProgress() {}, onStatus() {}, onGetDraftFolderURI() {}, onSendNotPerformed() { no("Betterbird did not send it."); }, onTransportSecurityError() {},
          onStopSending(id, status) {
            if (Components.isSuccessCode(status)) { yes(); return; }
            // the reason in words is known a moment later (Betterbird also shows it)
            setTimeout(() => { let why = ""; try { why = sender.sendReport.errMessage || ""; } catch (e) {} no("Betterbird could not send it. " + (why || "Error " + status.toString(16) + ".")); }, 200);
          },
        };
        Promise.resolve(sender.sendMessageFile(identity, account ? account.key : "", fields, file, true, false, Ci.nsIMsgSend.nsMsgDeliverNow, null, listener, null, null))
          .catch(e => no("Betterbird could not send it. " + (e && e.message ? String(e.message).split("\n")[0].slice(0, 200) : "")));
      });
    }
    return { sorterSend: {
      async sendFinished(mail, bytes) {
        try { return await send(mail, bytes); }
        catch (e) { throw e instanceof ExtensionError ? e : new ExtensionError("Betterbird could not send it: " + String((e && e.message) || e).split("\n")[0].slice(0, 200)); }
      },
    } };
  }
};
