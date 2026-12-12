# Signed releases

A code-signing certificate is bought from a certificate authority and costs money every year, so
this project does not have one. What it does instead:

* Every release has a `SHA256SUMS.txt` made by GitHub Actions (see `.github/workflows/release.yml`).
  Check yours in PowerShell: `Get-FileHash reticle-overlay-v1.5.0.zip -Algorithm SHA256`
* The app is plain Python source. You can read every line before you run it.
* If the project later gets an installer `.exe`, Windows SmartScreen may warn about an unknown
  publisher until it has a signature or enough downloads. That is normal for small projects.

If you want to sponsor a certificate, open a discussion.
