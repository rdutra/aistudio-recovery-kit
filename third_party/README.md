# Vendored agent skills

The skill folders in `.agents/skills/` are the installed upstream snapshots,
verified byte-for-byte against their locked GitHub commits on 2026-12-11.

- 32 game-development skills: gamedev-skills/awesome-gamedev-agent-skills,
  commit `523eb36dee00ab9c4c1d7a5eff1406e49ea5bc10`, Apache-2.0.
- find-skills: vercel-labs/skills, commit
  `71e158fd4abf3aa2f1c9d51d06e83d74a1cfa862`, MIT.

See `skills-lock.json` for individual source paths. Original license and notice
files are included in the matching subdirectories. The upstream skill contents
are unchanged; only their directory placement differs. When updating, preserve
notices, verify the new revision, and update the lock and skill contents together.
Pinokio-managed skills are excluded.
