# Architecture — public edition

- `wp_const` defines separate application/data identity and per-user defaults.
- `wp_public_policy` and `wp_net` guard outbound requests before I/O and at redirect boundaries.
- `wp_source_commons` accepts only official image URLs, validated IDs, approved license metadata and provenance; malformed/unverified data fail closed.
- `wp_sources` selects only public-supported sources and never falls back to unavailable private adapters. Local and online identities remain distinct.
- The UI, scheduler, gallery and atomic library settings build on the stable 2.x implementation, with public-mode assumptions tested separately.
- Private edition storage, cached photographs, keys, Git history and audit files are excluded. The user may operate both editions without sharing settings.
