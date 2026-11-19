# Skills vendored para el codegen de KOSMO

Estas skills se copian a `{workspace}/.opencode/skills/` en cada run (descubrimiento
automático de opencode desde el working directory). Son archivos SKILL.md de repos
públicos conocidos, con formato compatible (frontmatter `name` + `description`).

## Fuentes y licencias

| Skill | Fuente | Licencia |
|---|---|---|
| `frontend-design` | https://github.com/anthropics/skills (skills/frontend-design) | MIT |
| `test-driven-development` (+ writing-good-tests.md) | https://github.com/obra/superpowers | MIT |
| `verification-before-completion` | https://github.com/obra/superpowers | MIT |
| `systematic-debugging` | https://github.com/obra/superpowers | MIT |
| `backend-security` | Instrucciones propias de KOSMO | Uso interno |
| `kosmo-self-review` | Instrucciones propias de KOSMO (micro-ciclos con `.kosmo/check.py`) | Uso interno |

Los archivos siguen el formato estándar exigido por OpenCode. Las restricciones específicas de KOSMO
(PROHIBIDO levantar servidores de desarrollo sueltos, uso de `.kosmo/check.py --stage ...` y comandos del proyecto) viven
en el prompt (`verification_rules`) y en el AGENTS.md del workspace.
