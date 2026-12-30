# Sami Home Designer AI — Simple Dependency & Version Sync To-Do List

- [ ] **SDK / Runtime:** Confirm `local.properties` points to your `D:` Android SDK (or `.venv` / `D:\Dev\Tools\node_modules` is linked for Python/React).
- [ ] **Plugin & Package Sync:** Verify root `settings.gradle.kts` has `google()` and root `build.gradle.kts` declares every plugin version used in `app/build.gradle.kts`.
- [ ] **Optional Config Files:** If Firebase plugins are enabled, add `app/google-services.json` (or comment out the Firebase plugin lines until ready).
- [ ] **Verify Build:** Run Gradle Sync in Android Studio (or `start_project.bat` for React/Flask) and confirm 0 errors.
