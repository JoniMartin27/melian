# ADR-0002: Cúpulas de contexto — aislamiento, acotamiento y precedencia

> 🌐 [English](../../adr/0002-context-domes.md) · **Español** — la versión inglesa es la autoritativa

- **Estado**: Aceptado
- **Fecha**: 2026-11-30
- **Requisitos**: R5 (multiproyecto con cúpulas), R9 (fuentes de criterios)

## Contexto

El harness debe gestionar múltiples proyectos con múltiples repositorios y múltiples cúpulas de contexto cada uno, sin contaminación cruzada. Las cúpulas son contenedores de conocimiento (reglas, decisiones, documentación, criterios de validación) que se inyectan dinámicamente en el contexto del agente según el alcance de la tarea.

La investigación arrojó cinco señales convergentes:

- From the Engram project: «el coste de una nueva sesión es que vuelvas a explicar las decisiones» — la cúpula existe para que el agente consulte antes de preguntar.
- memoria acotada que **nunca trunca en silencio** — el desbordamiento es un error explícito que fuerza la consolidación.
- un solo escritor por estado — sin contaminación entre procesos.
- las fuentes de criterios adoptan el **formato SKILL.md (agentskills.io)** con precedencia jerárquica de carga.
- cúpulas de conocimiento gobernadas con compuertas de confianza (trust-gates).

## Decisión

1. **Una cúpula es un directorio de ficheros planos** (`cupula.yaml` + skills SKILL.md + documentos de criterios), versionado en git. Sin base de datos: el texto plano es la verdad.

2. **Jerarquía de precedencia de carga** (gana el más específico):
   `Global → Proyecto → Repo → Cúpula`. Un skill con el mismo nombre en dos niveles se resuelve por el más cercano al alcance de la tarea. La resolución es verificable en tests (precedencia determinista).

3. **Acotamiento explícito con error**: cada cúpula declara `max_context_chars`. Una carga que exceda el límite lanza `DomeOverflowError` con un desglose de tamaño por fuente — **nunca trunca en silencio**. El agente (o el humano) debe consolidar: fusionar, resumir o podar entradas, y reintentar.

4. **Inyección basada en alcance**: `CHM.resolve(task_scope) -> ContextPayload` ensambla el contexto inyectable para una tarea concreta: solo las cúpulas aplicables a ese alcance, con los skills resueltos por precedencia, validados contra el límite total.

5. **Las fuentes de criterios son skills SKILL.md**: ficheros con frontmatter YAML (`name`, `description`, `maturity`) y un cuerpo en markdown. `maturity` es obligatorio y acepta `verified | unverified` — un criterio alineado con SkillEvaluator (madurez = tests certificados).

6. **Un solo escritor por cúpula**: la API de escritura (`Dome.write`) es única y registra quién escribe; el estado interno no se comparte entre procesos sin pasar por ella.

## Alternativas rechazadas

- **Una base de datos o un almacén binario**: rompe el principio de texto plano auditable y dificulta el diff/review (F8).
- **Truncado automático al llegar al límite**: pierde criterio en silencio; la consolidación forzada preserva la calidad del conocimiento.
- **Skills en un formato propietario**: agentskills.io ya es el estándar de facto, validado 4 veces en la investigación; uno a medida aislaría el harness del ecosistema.

## Consecuencias

- **Positivas**: aislamiento verificable por test; contexto acotado = coste controlado (sinergia con R4); criterios portables entre harnesses; el desbordamiento enseña exactamente qué consolidar.
- **Negativas**: el agente debe gestionar activamente el tamaño de sus cúpulas (un coste de disciplina); la precedencia añade complejidad de resolución.
- **Mitigación**: el error de desbordamiento incluye el desglose por fuente para que consolidar sea mecánico; la precedencia queda validada en tests de resolución determinista.
