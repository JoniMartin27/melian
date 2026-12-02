# Contribuir a Melian

> 🌐 [English](./CONTRIBUTING.md) · **Español** — la versión inglesa es la autoritativa

Gracias por considerar una contribución.

## ¿Primera vez por aquí?

1. **Lee el [README](README.md)** — especialmente el Quickstart: cinco minutos para ver el ciclo completo de contratos corriendo sin API keys.
2. **Corre la suite**: `pip install -e ".[test]" && pytest` — 414 tests, cero dependencias, ~90 segundos.
3. **Ojea el [AGENTS.md](AGENTS.md)** — está escrito para agentes de IA, pero le explica el espíritu del repo a cualquier contribuidor.
4. **Elige algo**: recorre los issues abiertos; los pequeños y bien acotados son la mejor puerta de entrada. Para cambios mayores, abre primero un issue.
5. **Flujo de PR**: rama de feature desde `main` → tests en verde → CI en verde → PR con una descripción clara.

## Qué no aceptamos

- **Código copiado.** Melian es 100% original por diseño: las ideas del open source son bienvenidas y se citan en un ADR; el código no. Si un PR toma implementación prestada, se rechazará — di de dónde viene la idea.
- **Tests que no testean**, o que dependen de rutas absolutas, del entorno de tu máquina o de una red viva. La suite corre en verde en una máquina CI recién creada y sin credenciales.
- **Nuevas dependencias de runtime.** Stdlib con cero dependencias es una decisión de diseño nuclear, no un accidente. Las propuestas que añadan imports fuera de la biblioteca estándar necesitan un caso muy fuerte (un ADR).

## Convenciones

- Python 3.10+, solo stdlib en `melian/` (el paquete) — el tooling de tests puede usar pytest.
- Módulos nuevos: primero los tests, docstrings siguiendo la estructura existente (qué hace, uso típico, notas de diseño).
- Las decisiones de arquitectura aterrizan como ADRs en `docs/adr/` — si tu cambio contradice una, tu PR debe proponer el ADR de reemplazo.
- Cada commit debería mantener la suite en verde; la CI es la compuerta.

## ¿Preguntas?

Abre un issue con la etiqueta `question`. Inglés o español, ambos valen.
