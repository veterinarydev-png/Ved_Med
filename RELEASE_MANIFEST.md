# Vet_Med — Release manifest status

- Latest published Windows release: `0.4.20`
- Current candidate: `0.4.21`
- Candidate acceptance run: [GitHub Actions #50688119398](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217)
- Candidate artifact: `vet-med-v1-installer-15.zip`, Artifact ID `17391383719`
- Candidate artifact retention: until 27 December 2026
- Candidate installer: `Vet med_0.4.21_x64-setup.exe`
- Candidate build time: `2026-12-20T22:31:21.8178380+00:00`
- API origin: `https://vetmed.local:8765`
- Installer size: 2,092,441 bytes
- Installer SHA-256: `959647E2FEC7FFC14357DFEB1A8DD2EEC84759FB498920F47452F5494A496C72`
- Manifest SHA-256: `2d8c099e13a9fdb63b7fb31c85992a7672d1a8e432cca13c5b8ab9fdbfd68386`
- Code signing: **not configured**.

The 0.4.21 candidate passed the automated V1 acceptance workflow, including clean Windows first-run provisioning. It is still a CI artifact, not a published GitHub Release. The latest published release remains 0.4.20.

SHA-256 verifies file integrity against this manifest; it does not establish publisher identity. Do not distribute the unsigned candidate as a production installer until Authenticode signing, physical clinic acceptance, and clinic-owner approval are complete.
