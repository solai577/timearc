/*
 * TimeArc landing page — fills the download line from GitHub Releases.
 *
 * External requests made by this file:
 *   1. GET https://api.github.com/repos/solai577/timearc/releases/latest
 *   2. Only if the release JSON has no sha256 digest for the installer:
 *      the release's SHA256SUMS.txt asset, to read the line matching the
 *      installer name.
 * Nothing else. If anything fails (offline, rate limit, missing asset),
 * the button keeps its GitHub Releases fallback link and the page shows
 * "Download from GitHub Releases". No error escapes this file.
 */
(function () {
  "use strict";

  var API_URL = "https://api.github.com/repos/solai577/timearc/releases/latest";
  var FALLBACK_URL = "https://github.com/solai577/timearc/releases/latest";
  var FALLBACK_LABEL = "Download from GitHub Releases";
  var FALLBACK_SHA = "SHA-256 in SHA256SUMS.txt";
  var INSTALLER_RE = /^TimeArcSetup-.*\.exe$/;
  var SUMS_NAME = "SHA256SUMS.txt";

  function byId(id) {
    try {
      return document.getElementById(id);
    } catch (e) {
      return null;
    }
  }

  function setText(id, text) {
    var el = byId(id);
    if (el) el.textContent = text;
  }

  function showFallback() {
    var btn = byId("downloadBtn");
    if (btn) {
      btn.setAttribute("href", FALLBACK_URL);
      btn.removeAttribute("data-live");
      btn.setAttribute("title", FALLBACK_LABEL);
    }
    setText("releaseSize", FALLBACK_LABEL);
    var sha = byId("releaseSha");
    if (sha) {
      sha.textContent = FALLBACK_SHA;
      sha.classList.remove("is-hash");
      sha.removeAttribute("title");
    }
    var line = byId("releaseLine");
    if (line) {
      line.setAttribute("data-state", "fallback");
      line.classList.remove("has-hash");
    }
  }

  function digestFromAsset(asset) {
    var digest = asset && typeof asset.digest === "string" ? asset.digest : "";
    var match = digest.match(/^sha256:([a-fA-F0-9]{64})$/);
    return match ? match[1].toLowerCase() : "";
  }

  function parseSums(text, fileName) {
    var lines = String(text || "").split(/\r?\n/);
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].replace(/^\s+|\s+$/g, "");
      if (!line) continue;
      var match = line.match(/^([a-fA-F0-9]{64})\s+\*?(.+)$/);
      if (match && match[2].replace(/^\s+|\s+$/g, "") === fileName) {
        return match[1].toLowerCase();
      }
    }
    return "";
  }

  function formatSize(bytes) {
    if (typeof bytes !== "number" || !isFinite(bytes) || bytes <= 0) return "";
    var mb = bytes / 1000000;
    if (mb >= 1) return mb.toFixed(1) + " MB";
    return Math.max(1, Math.round(bytes / 1000)) + " KB";
  }

  function versionFrom(release, installer) {
    var tag = release && typeof release.tag_name === "string" ? release.tag_name : "";
    var version = tag.replace(/^v/i, "");
    if (!version) {
      var match = installer.name.match(/^TimeArcSetup-(.+)\.exe$/);
      version = match ? match[1] : "";
    }
    return version || "1.4.0";
  }

  function apply(release, installer, sha) {
    var btn = byId("downloadBtn");
    if (btn) {
      btn.setAttribute("href", installer.browser_download_url);
      btn.setAttribute("data-live", "true");
      btn.removeAttribute("title");
    }

    setText("releaseVersion", versionFrom(release, installer));

    var size = formatSize(installer.size);
    setText("releaseSize", size || "GitHub Releases");

    var shaEl = byId("releaseSha");
    if (shaEl) {
      if (sha) {
        shaEl.textContent = "SHA-256 " + sha;
        shaEl.setAttribute("title", sha);
        shaEl.classList.add("is-hash");
      } else {
        shaEl.textContent = FALLBACK_SHA;
        shaEl.classList.remove("is-hash");
        shaEl.removeAttribute("title");
      }
    }

    var line = byId("releaseLine");
    if (line) {
      line.setAttribute("data-state", "live");
      line.classList.toggle("has-hash", !!sha);
    }
  }

  function isHttpUrl(value, host) {
    if (typeof value !== "string") return false;
    try {
      var url = new URL(value);
      return url.protocol === "https:" && url.hostname === host;
    } catch (e) {
      return false;
    }
  }

  async function loadRelease() {
    try {
      var response = await fetch(API_URL, {
        method: "GET",
        credentials: "omit",
        cache: "no-store",
        headers: { Accept: "application/vnd.github+json" }
      });
      if (!response || !response.ok) {
        throw new Error("GitHub API answered " + (response ? response.status : "nothing"));
      }

      var release = await response.json();
      var assets = release && Array.isArray(release.assets) ? release.assets : [];
      var installer = null;
      var sums = null;
      for (var i = 0; i < assets.length; i++) {
        var asset = assets[i];
        if (!asset || typeof asset.name !== "string") continue;
        if (!installer && INSTALLER_RE.test(asset.name)) installer = asset;
        else if (!sums && asset.name === SUMS_NAME) sums = asset;
      }

      if (!installer || !isHttpUrl(installer.browser_download_url, "github.com")) {
        throw new Error("installer asset not found in the latest release");
      }

      /* Usually the release API already carries the immutable SHA-256 digest
         GitHub computed at upload time; that keeps this page on api.github.com.
         Fall back to reading SHA256SUMS.txt when the digest is absent. */
      var sha = digestFromAsset(installer);
      if (!sha && sums && isHttpUrl(sums.browser_download_url, "github.com")) {
        try {
          var sumsResponse = await fetch(sums.browser_download_url, {
            method: "GET",
            credentials: "omit",
            cache: "no-store"
          });
          if (sumsResponse && sumsResponse.ok) {
            sha = parseSums(await sumsResponse.text(), installer.name);
          }
        } catch (e) {
          sha = "";
        }
      }

      apply(release, installer, sha);
    } catch (e) {
      showFallback();
    }
  }

  try {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", function () {
        loadRelease();
      });
    } else {
      loadRelease();
    }
  } catch (e) {
    try {
      showFallback();
    } catch (ignored) {
      /* the static fallback markup is already in the HTML */
    }
  }
})();
