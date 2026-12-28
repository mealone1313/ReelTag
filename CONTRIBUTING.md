# Contributing to ReelTag

## Before submitting a change

- Keep changes focused and preserve existing behavior unless a behavior change
  is intentional and documented.
- Run `python3 -m unittest discover -s tests`.
- Run `python3 -m py_compile ReelTag.py ReelTagQt.py reeltag_core.py
  build-portable.py tests/*.py` and `bash -n install-video-tags.sh`.
- Run `ruff check .` and `ruff format --check .` after installing
  `requirements-dev.txt`.
- Update the README when commands, file locations, supported behavior, or UI
  labels change.
- Do not include generated packages, virtual environments, caches, databases,
  private video paths, credentials, tokens, or other personal data.

## Windows release signing

Tagged Windows builds require two repository Actions secrets:

- `WINDOWS_SIGNING_CERTIFICATE`: a base64-encoded `.pfx` Authenticode
  certificate.
- `WINDOWS_SIGNING_PASSWORD`: the certificate password.

Store the certificate only in the protected GitHub secret, never in the
repository. The tagged build signs and verifies `ReelTag.exe` with SHA-256 and
a DigiCert RFC 3161 timestamp before creating the release archive.

After a `v*` tag passes the portable Windows and Linux jobs, the same workflow
publishes both archives to the corresponding GitHub Release. It creates a
release with generated notes when needed, or replaces the two assets on a
rerun. Do not push a release tag until both signing secrets are configured and
the full main-branch CI run is green.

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
