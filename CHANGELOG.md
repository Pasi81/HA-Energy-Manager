# Changelog

## 0.4.0

- Add an integrated device manager with stable local device IDs and a
  documented, read-only registry API for future consumers.
- Synchronize verified battery and vehicle settings through the EOS v0.4.2
  configuration API, preserve unmanaged settings, and surface conflicts and
  per-device sync errors.
- Archive and restore managed records without deleting their EOS configuration.
- Migrate existing entries to the stable device metadata schema.
