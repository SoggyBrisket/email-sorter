"""Windows notifications for calendar reminders.

The reminders are handed to Windows itself ahead of time (scheduled toast notifications), so they appear at the right moment even when
Email Sorter is closed. Windows drops one only if the computer was off or asleep at that moment and for five minutes after it; the app
shows those the next time it opens (see agenda.due). Snooze and Dismiss on the notification are handled by Windows.

Nothing is installed for this: Windows PowerShell, which comes with Windows, makes the calls. The reminders go to it as data on its
standard input and never become part of a command.

    python toasts.py --clear      takes every waiting reminder of this copy out of Windows (the uninstaller runs this)
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GROUP = hashlib.sha256(os.path.normcase(str(ROOT)).encode("utf-8")).hexdigest()[:16]   # two copies of the app never touch each other's reminders

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
try {
$job = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd())) | ConvertFrom-Json
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.UI.Notifications.ScheduledToastNotification, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($job.app)

function Make($r) {
  $lines = @($r.title)
  if ($r.start) {
    $d = [DateTimeOffset]::FromUnixTimeSeconds($r.start).LocalDateTime
    $lines += $(if ($r.all_day) { $d.ToLongDateString() } else { $d.ToString('dddd') + ' ' + $d.ToShortTimeString() })
  }
  if ($r.text) { $lines += $r.text }
  $t = ($lines | ForEach-Object { '<text>' + [Security.SecurityElement]::Escape($_) + '</text>' }) -join ''
  $x = New-Object Windows.Data.Xml.Dom.XmlDocument
  $x.LoadXml('<toast scenario="reminder"><visual><binding template="ToastGeneric">' + $t + '</binding></visual><actions>' +
    '<input id="wait" type="selection" defaultInput="10"><selection id="5" content="5 minutes"/><selection id="10" content="10 minutes"/>' +
    '<selection id="30" content="30 minutes"/><selection id="60" content="1 hour"/><selection id="1440" content="1 day"/></input>' +
    '<action activationType="system" arguments="snooze" hint-inputId="wait" content=""/>' +
    '<action activationType="system" arguments="dismiss" content=""/></actions></toast>')
  return $x
}

$failed = 0; $why = ''
function Setting { try { return [string]$notifier.get_Setting() } catch { return '' } }
$setting = Setting
if (-not $setting) {
  # Windows drops scheduled notifications of an app that has never shown one, without an error. So the first one is shown unseen and taken away again.
  $first = New-Object Windows.UI.Notifications.ToastNotification (Make @{ title = 'Email Sorter' })
  $first.SuppressPopup = $true; $first.Tag = 'first'; $first.Group = $job.group
  $notifier.Show($first)
  for ($i = 0; $i -lt 20 -and -not $setting; $i++) { Start-Sleep -Milliseconds 250; $setting = Setting }
  [Windows.UI.Notifications.ToastNotificationManager]::History.Remove('first', $job.group, $job.app)
}
if ($job.show) { $notifier.Show((New-Object Windows.UI.Notifications.ToastNotification (Make $job.show))) }
elseif (-not $job.look) {
  $want = @{}; foreach ($r in @($job.add)) { if ($r) { $want[$r.tag] = $r } }
  $keep = @{}; foreach ($k in @($job.keep)) { if ($k) { $keep[$k] = 1 } }
  foreach ($s in @($notifier.GetScheduledToastNotifications())) {
    if ($s.Group -ne $job.group) { continue }
    if ($want.ContainsKey($s.Tag)) { $want.Remove($s.Tag) }
    elseif (-not $keep.ContainsKey($s.Tag)) { $notifier.RemoveFromSchedule($s) }
  }
  foreach ($r in $want.Values) {
    try {
      $n = New-Object Windows.UI.Notifications.ScheduledToastNotification (Make $r), ([DateTimeOffset]::FromUnixTimeSeconds($r.at))
      $n.Tag = $r.tag; $n.Group = $job.group
      $notifier.AddToSchedule($n)
    } catch { if ($r.at -gt [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) { $failed++; $why = $_.Exception.Message } }
  }
}
$seen = @(); if ($job.seen) { $seen = @([Windows.UI.Notifications.ToastNotificationManager]::History.GetHistory($job.app) | Where-Object { $_.Group -eq $job.group } | ForEach-Object { $_.Tag }) }
$tags = @(@($notifier.GetScheduledToastNotifications()) | Where-Object { $_.Group -eq $job.group } | ForEach-Object { $_.Tag })
[Console]::Out.Write((ConvertTo-Json -Compress @{ setting = $setting; tags = $tags; seen = $seen; failed = $failed; why = $why }))
} catch { [Console]::Out.Write((ConvertTo-Json -Compress @{ error = $_.Exception.Message })) }
"""


def available():
    return os.name == "nt"


def register(app_id):
    """Tell Windows the name and icon to show on the notifications. For your own user only; Windows needs no shortcut then."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\AppUserModelId\\" + app_id) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_EXPAND_SZ, "Email Sorter" + (" (Test)" if app_id.endswith(".Test") else ""))
        winreg.SetValueEx(k, "IconUri", 0, winreg.REG_EXPAND_SZ, str(ROOT / "web" / "icon.png"))


def _run(job):
    import common
    import winapi
    register(winapi.APP_ID)
    data = base64.b64encode(json.dumps(dict(job, app=winapi.APP_ID, group=GROUP)).encode("utf-8"))
    r = subprocess.run([common.system_exe("powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
                       input=data, capture_output=True, timeout=40, creationflags=0x08000000)
    out = r.stdout.decode("utf-8", "replace").strip()
    if r.returncode or not out.startswith("{"):
        raise RuntimeError(((r.stderr or r.stdout).decode("utf-8", "replace").strip() or "PowerShell gave no answer")[:400])
    res = json.loads(out)
    if res.get("error"):
        raise RuntimeError(res["error"][:400])
    return res


def turned_off(app_id):
    """Which switch in Windows' own Settings > System > Notifications is off: "user" (all notifications), "app" (this app's) or ""."""
    import winreg
    base = "Software\\Microsoft\\Windows\\CurrentVersion\\"
    for key, name, who in ((base + "PushNotifications", "ToastEnabled", "user"), (base + "Notifications\\Settings\\" + app_id, "Enabled", "app")):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                if winreg.QueryValueEx(k, name)[0] == 0:
                    return who
        except OSError:   # never changed, so it is on
            pass
    return ""


def shown():
    """Tags of this copy's reminders that Windows has put up and that are still in its notification centre."""
    return _run({"show": None, "seen": True, "look": True})["seen"]


def sync(add, keep=()):
    """Make Windows hold exactly these reminders: [{tag, at, title, start, all_day, text}]. `keep`: tags that may stay if they are there (snoozed ones)."""
    return _run({"add": list(add), "keep": list(keep)})


def show(title, text):
    """One notification right now."""
    return _run({"show": {"title": title, "text": text}})


if __name__ == "__main__":
    if "--clear" in sys.argv and available():
        sys.path.insert(0, str(ROOT))
        try:
            sync([])
        except Exception as e:
            print(e)
            sys.exit(1)
