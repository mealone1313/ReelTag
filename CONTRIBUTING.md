# Contributing to ReelTag

## Before submitting a change

- Keep changes focused and preserve existing behavior unless a behavior change
  is intentional and documented.
- Run `python3 -m unittest discover -s tests`.
- Run `python3 -m py_compile ReelTag.py ReelTagQt.py reeltag_core.py
  build-portable.py tests/*.py` and `bash -n install-video-tags.sh`.
- Run `bash -n uninstall-video-tags.sh` and the focused uninstaller tests for
  Linux install/removal changes.
- Run `ruff check .` and `ruff format --check .` after installing
  `requirements-dev.txt`.
- Update the README when commands, file locations, supported behavior, or UI
  labels change.
- Do not include generated packages, virtual environments, caches, databases,
  private video paths, credentials, tokens, or other personal data.

## Windows release signing

Windows portable builds support these optional repository Actions secrets:

- `WINDOWS_SIGNING_CERTIFICATE`: a base64-encoded `.pfx` Authenticode
  certificate.
- `WINDOWS_SIGNING_PASSWORD`: the certificate password.

These are encrypted GitHub Actions repository configuration values. They are
not read by normal source, Linux user, or portable installations. If both
secrets are absent, the build explicitly produces an unsigned
portable/source-available Windows artifact. If both are present, the tagged
build signs and verifies `ReelTag.exe` with SHA-256 and a DigiCert RFC 3161
timestamp before creating the release archive. If exactly one is present, the
workflow fails rather than silently changing signing mode.

Store the certificate only in the protected GitHub secret, never in the
repository.

The current workflow expects a PKCS #12 (`.pfx`/`.p12`) file that contains:

- an Authenticode code-signing certificate issued to the verified publisher
  identity shown to users and whose Enhanced Key Usage permits code signing;
- the matching exportable private key; and
- the issuing intermediate certificate chain needed to validate to a trusted
  root.

Use an identity issued by a public CA in the Microsoft Trusted Root Program for
a publicly distributed Windows release. A self-signed certificate is suitable
only for local or managed-enterprise testing and does not provide public
Windows or SmartScreen trust. Even a publicly trusted OV or EV signature can
show an initial SmartScreen warning while the verified publisher identity
builds reputation.

Since June 2023, public CAs commonly require new code-signing private keys to
remain in certified hardware or a cloud HSM. If the key is not exportable, do
not weaken the provider's key protection or manufacture a PFX. Keep this
workflow disabled for that certificate and integrate the CA's cloud/HSM signer
(or a service such as Microsoft Artifact Signing) instead.

For an authorized, exportable PFX:

1. Use the certificate provider's Windows export flow. In Certificate Manager,
   choose the signing certificate, select **All Tasks > Export**, export the
   private key, include all certificates in the certification path, choose
   PKCS #12, and set a strong PFX password.
2. Convert the PFX locally without printing it:

   ```powershell
   [Convert]::ToBase64String(
     [IO.File]::ReadAllBytes("C:\secure\reeltag-signing.pfx")
   ) | Set-Clipboard
   ```

3. In **GitHub > Settings > Secrets and variables > Actions**, add the
   clipboard value as `WINDOWS_SIGNING_CERTIFICATE` and the PFX password as
   `WINDOWS_SIGNING_PASSWORD`. Clear the clipboard and keep the original PFX
   outside the repository. A GitHub secret is limited to 48 KB, so an encoded
   PFX that exceeds that limit must use a managed signer or another approved
   secrets mechanism.
4. Use repository or environment protection with the minimum required
   reviewers. GitHub users with repository write access can use repository
   secrets through Actions, so keep this capability limited to trusted
   maintainers and review workflow/log behavior after configuration.
5. After a signed test run, verify that `signtool verify /pa /v ReelTag.exe`
   succeeds and identifies the intended publisher, and that the RFC 3161
   timestamp is present. The workflow uses
   `http://timestamp.digicert.com`, SHA-256 for both the file digest and
   timestamp digest, and fails if signing or Authenticode verification fails.

When configured, the workflow signs and verifies the main `ReelTag.exe`. A
managed signing service or a stricter packaging policy can additionally sign
supported PE files bundled inside the portable directory. Never commit, upload,
echo, or paste the PFX, password, decoded bytes, or private key into logs or
issues.

After a `v*` tag passes the portable Windows and Linux jobs, each archive is
given a SHA-256 sidecar. The separate post-build publishing workflow verifies
the archive against that sidecar, creates `SHA256SUMS.txt`, reads the Windows
signed/unsigned status from the package, and refuses publication on a mismatch
or unknown status. It receives elevated `contents: write` access only after a
successful tag build; reusable PR builds remain read-only. The publishing job
creates a release with signing disclosure and generated notes when needed, or
replaces the assets and disclosure on a rerun. Checksums detect mismatch with
the release manifest but are not independent publisher trust. Do not push a
release tag until the full main-branch CI run is green.

References:

- [Microsoft SignTool guidance](https://learn.microsoft.com/en-us/windows/win32/seccrypto/using-signtool-to-sign-a-file)
- [Microsoft Windows code-signing options](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/code-signing-options)
- [GitHub Actions secrets reference](https://docs.github.com/en/actions/reference/security/secrets)
- [GitHub Actions secure-use reference](https://docs.github.com/en/actions/reference/secure-use)

## AI-assisted contributions

AI tools may assist with a contribution, but the person submitting the change
is responsible for the final result. Before submitting AI-assisted work:

1. Understand and manually review every proposed change.
2. Verify that generated code and documentation are accurate, secure, and
   appropriate for this project.
3. Run the relevant tests and add focused tests for new or changed behavior.
4. Check that the output does not copy incompatible third-party code, expose
   private information, or include fabricated claims.
5. Disclose substantial AI assistance in the pull request description and
   identify any generated material that may need closer licensing or security
   review.

GitHub's general Acceptable Use Policies, Terms of Service, and responsible-use
guidance still apply. AI output is a draft, not a substitute for human review.

- [GitHub Acceptable Use Policies](https://docs.github.com/site-policy/acceptable-use-policies/github-acceptable-use-policies)
- [GitHub Terms of Service](https://docs.github.com/site-policy/github-terms/github-terms-of-service)
- [GitHub Synthetic Media and AI Tools](https://docs.github.com/site-policy/acceptable-use-policies/github-synthetic-media-and-ai-tools)
- [GitHub Copilot responsible use](https://docs.github.com/copilot/responsible-use/copilot-coding-agent)

## Pull requests

Describe the problem, the chosen solution, testing performed, and any
user-visible impact. Keep unrelated cleanup out of feature or fix pull
requests.
