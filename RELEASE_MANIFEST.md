# Vet_Med — Release manifest status

- Latest published Windows release: `0.4.20`
- Current candidate: `0.4.21`
- Candidate acceptance run: [GitHub Actions #50686135217](https://github.com/veterinarydev-png/Ved_Med/actions/runs/50686135217)
- Candidate artifact: `vet-med-v1-installer-8.zip`, Artifact ID `17390946183`
- Candidate artifact retention: until 27 December 2026
- Candidate installer: `Vet med_0.4.21_x64-setup.exe`
- Candidate build time: `2026-12-20T22:13:09.5347603+00:00`
- API origin: `https://vetmed.local:8765`
- Installer size: 2,094,955 bytes
- Installer SHA-256: `BE006B5CE3B8F4EB912ADC4438AAD636982B9A59A15FB83E314D0432F5F0C4C2`
- Manifest SHA-256: `fa10235889b2dc4c71c400277e6a0b3efa67edeb54505ba9dfae94bdafa47178`
- Code signing: **not configured**.

The 0.4.21 candidate passed the automated V1 acceptance workflow, including clean Windows first-run provisioning. It is still a CI artifact, not a published GitHub Release. The latest published release remains 0.4.20.

SHA-256 verifies file integrity against this manifest; it does not establish publisher identity. Do not distribute the unsigned candidate as a production installer until Authenticode signing, physical clinic acceptance, and clinic-owner approval are complete.
