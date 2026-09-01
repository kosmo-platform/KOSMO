# Skills vendored para el codegen de KOSMO

Estas skills se copian a `{workspace}/.opencode/skills/` en cada run (descubrimiento
automático de opencode desde el working directory). Son archivos SKILL.md de repos
públicos conocidos, con formato compatible (frontmatter `name` + `description`).

## Fuentes y licencias

| Skill | Fuente | Licencia |
|---|---|---|
| `minimalist-ui` | https://github.com/Leonxlnx/taste-skill (skills/minimalist-skill) | MIT |
| `high-end-visual-design` | https://github.com/Leonxlnx/taste-skill (skills/soft-skill) | MIT |
| `test-driven-development` (+ writing-good-tests.md) | https://github.com/obra/superpowers | MIT |
| `verification-before-completion` | https://github.com/obra/superpowers | MIT |
| `systematic-debugging` | https://github.com/obra/superpowers | MIT |

Los archivos se conservan VERBATIM (solo se renombró la carpeta para que coincida con el
`name` del frontmatter, requisito de opencode). Las restricciones específicas de KOSMO
(PROHIBIDO levantar servidores, comandos del proyecto: pytest/ruff/tsc/eslint/bun) viven
en el prompt (`verification_rules`) y en el AGENTS.md del workspace — las skills no se
modifican.

Ninguna de estas skills levanta servidores ni hace smoke tests: solo guían testing
unitario (pytest/bun test) y verificación de evidencia antes de declarar completado.
