# Inter font

The app uses **Inter** (SIL Open Font License 1.1, https://github.com/rsms/inter).
The TTF files are not stored in git: GitHub Actions downloads them into this folder
before every build (see `.github/workflows/apps.yml`, step "Inter font").
To build on your own computer, download the Inter release zip and copy
`Inter-Regular.ttf`, `Inter-Medium.ttf`, `Inter-SemiBold.ttf` and `Inter-Bold.ttf` here.
