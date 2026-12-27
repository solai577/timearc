# Code signing TimeArc

TimeArc 1.4.0 is published **unsigned**. Windows therefore shows an "Unknown publisher" prompt and SmartScreen may warn the first time the installer is downloaded. This page explains why signing matters, how `build.ps1` signs when a certificate is configured, how to buy and import a certificate, and what signing does and does not promise.

The build pipeline is signing-ready today; no certificate is configured on the build machine, so the release is unsigned and the download page and release notes say so plainly.

## Why sign

- **Publisher identity.** A valid Authenticode signature names the publisher in the UAC / SmartScreen prompt instead of "Unknown publisher".
- **Tamper evidence.** Windows can verify that the installer and `TimeArc.exe` were signed by that publisher and were not modified afterwards.
- **SmartScreen reputation.** Reputation is tied to the signing certificate. A new certificate starts with no reputation, so warnings do not disappear the moment you sign (see the caveat below).

With no certificate configured, `build.ps1` prints `SIGNING: skipped (no certificate configured)`, builds an unsigned installer, and writes `"signed": false` to `release\build-info.json`.

## Signing modes

`build.ps1` supports two modes. Pick one; setting both `TIMearc_SIGN_THUMBPRINT` and `TIMearc_SIGN_PFX` is an error.

### 1. Certificate in the Windows certificate store (thumbprint)

Use this when the certificate and its private key live in `Cert:\CurrentUser\My` (typical for a per-user import or a CA installer) or `Cert:\LocalMachine\My`.

```powershell
$env:TIMearc_SIGN_THUMBPRINT = "0123456789ABCDEF0123456789ABCDEF01234567"
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

- Spaces in the thumbprint are ignored; hex case does not matter.
- The certificate must exist in one of the two `My` stores **and** have a private key (`HasPrivateKey`).
- The build fails before freezing if no matching certificate with a private key is found.

### 2. PFX file

Use this when you keep the certificate as a `.pfx` file outside the repository.

```powershell
$env:TIMearc_SIGN_PFX = "C:\keys\timearc-codesign.pfx"
$env:TIMearc_SIGN_PFX_PASSWORD = "your-pfx-password"
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

- The PFX file must exist or the build fails before freezing.
- Keep the PFX and its password out of the repository, out of logs and out of screenshots. Passwords are never printed by `build.ps1`.
- A PFX without a password is passed to `signtool` without `/p`; if the file is password-protected the build fails with a signtool error.

### Environment variables

| Variable | Required | Meaning |
| --- | --- | --- |
| `TIMearc_SIGN_THUMBPRINT` | one of the two modes | Thumbprint of a code-signing certificate with a private key in `Cert:\CurrentUser\My` or `Cert:\LocalMachine\My`. |
| `TIMearc_SIGN_PFX` | one of the two modes | Full path to a code-signing `.pfx` file. |
| `TIMearc_SIGN_PFX_PASSWORD` | with PFX | Password for the PFX. Never logged. |
| `TIMearc_TIMESTAMP_URL` | no | RFC 3161 timestamp server. Default `http://timestamp.digicert.com`. |
| `TIMearc_SIGNTOOL` | no | Full path to `signtool.exe`. When unset, `build.ps1` looks on `PATH`, then for the newest `x64\signtool.exe` under `%ProgramFiles(x86)%\Windows Kits\10\bin`. |

Clear the variables when you are done (`Remove-Item Env:TIMearc_SIGN_*`) so later unsigned builds do not try to sign.

## Buying and importing a certificate

Only a **code-signing** certificate works — a TLS/SSL certificate will not sign an executable.

1. Buy a code-signing certificate from a publicly trusted certificate authority (a standard organization-validated "OV" code-signing certificate is the usual choice for a small project; extended-validation "EV" certificates cost more and often ship on a hardware token).
2. Complete the CA's identity verification. For an individual, this usually means a government ID and a live check; for an organization, registration documents.
3. Install or download the certificate:
   - If the CA installs it into your Windows certificate store, list candidates and note the thumbprint and `HasPrivateKey`:
     ```powershell
     Get-ChildItem Cert:\CurrentUser\My | Select-Object Subject, Thumbprint, HasPrivateKey, NotAfter
     ```
     Then use `TIMearc_SIGN_THUMBPRINT`.
   - If the CA gives you a `.pfx` download, store it outside the repository (for example `C:\keys\`) and use `TIMearc_SIGN_PFX` + `TIMearc_SIGN_PFX_PASSWORD`. To import it into the store instead:
     ```powershell
     Import-PfxCertificate -FilePath C:\keys\timearc-codesign.pfx -CertStoreLocation Cert:\CurrentUser\My
     ```
     Then use its thumbprint.
4. Many CAs now ship hardware-token or cloud-HSM certificates whose private key cannot be exported or read from a plain store entry. `build.ps1` does not support those yet; choose a mode above or wire the CA's own signing tool into `Invoke-SignAndVerify`.

## What the build does and verifies

1. `Get-SigningConfig` runs before the unit tests and before freezing. A configured-but-invalid setup (missing certificate, missing private key, missing PFX, missing `signtool.exe`) aborts the build immediately with `SIGNING FAILED: ...` instead of producing a half-signed release.
2. After PyInstaller freezes the app, `build.ps1` signs `dist\TimeArc\TimeArc.exe`:
   ```
   signtool.exe sign /fd SHA256 /tr <timestamp-url> /td SHA256 (/sha1 <thumbprint> | /f <pfx> /p <password>) <file>
   ```
3. After Inno Setup compiles the installer, `build.ps1` signs `release\TimeArcSetup-<version>.exe` the same way.
4. After each signing call it verifies the file with `Get-AuthenticodeSignature`:
   - `Status` must be `Valid`; anything else aborts with `SIGNING FAILED: <status>`.
   - A timestamp countersignature must be present; an unsigned-by-timestamp result aborts with `SIGNING FAILED: no timestamp`.
   - A non-zero `signtool` exit aborts with `SIGNING FAILED: signtool exit <code>`.
   - On success it logs `SIGNED: <path> signer=<subject>`.
5. Inno packages the signed `TimeArc.exe` because signing happens before step `[6/6]`.
6. After hashing the installer, `build.ps1` writes `release\build-info.json`:

   ```json
   {
     "version": "1.4.0",
     "signed": false,
     "installer": "TimeArcSetup-1.4.0.exe",
     "size": 15000000,
     "sha256": "<installer sha256>",
     "exe_sha256": "<dist\\TimeArc\\TimeArc.exe sha256>",
     "built_at": "2026-12-25T12:00:00Z"
   }
   ```

   `version`, `signed`, `installer`, `size`, `sha256`, `exe_sha256` and `built_at` (UTC, ISO 8601) are always present. The build summary ends with `SIGNED=yes` or `SIGNED=no`.
7. Never describe a build as signed unless `build-info.json` says `"signed": true` and `Get-AuthenticodeSignature` reports `Valid` on both the installer and the installed `TimeArc.exe`.

Timestamping (`/tr` + `/td SHA256`) keeps the signature valid after the certificate expires. If the timestamp authority is unreachable, `signtool` fails and the build aborts rather than shipping an untimestamped signature.

## SmartScreen reputation: what signing does not promise

- **A new OV certificate still warns.** SmartScreen builds reputation per certificate/subject from downloads and installs over time. A freshly issued certificate has no history, so "Windows protected your PC" can still appear until that reputation accumulates. There is no fixed waiting period.
- **EV certificates** are reported to receive SmartScreen trust more readily, but they cost more and usually arrive on hardware tokens that this pipeline does not read directly.
- **Azure Trusted Signing** (Microsoft's cloud signing service) is not wired into `build.ps1` yet. Adding it would mean a separate signing call in `Invoke-SignAndVerify` and an Azure credential step in CI.
- **Reputation is not transferable.** Replacing the certificate resets the history tied to the old one.
- **The update path does not trust signatures alone.** One-click updates always verify the SHA-256 of the downloaded installer against the release's `SHA256SUMS.txt`; the update feed itself is restricted to `https://github.com/solai577/timearc/releases/...` and `https://api.github.com/...`.
