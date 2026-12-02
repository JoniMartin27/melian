# ADR-0001: Arquitectura orientada a eventos con un micrónúcleo

> 🌐 [English](../../adr/0001-event-driven-microkernel.md) · **Español** — la versión inglesa es la autoritativa

- **Estado**: Aceptado
- **Fecha**: 2026-11-30

## Contexto

El harness debe orquestar contratos de ejecución agéntica de larga duración, con sprints diurnos y nocturnos donde la supervisión humana nunca bloquea la ejecución, soportar múltiples proyectos y cúpulas de contexto, y mantenerse agnóstico respecto a modelos/CLIs así como respecto a lenguajes/arquitecturas.

## Decisión

Adoptar una **arquitectura orientada a eventos (EDA)** con un núcleo mínimo (**micrónúcleo**):

- El núcleo (`melian/core`) contiene solo el ciclo de vida de los contratos (SMC) y la jerarquía de contexto (CHM), sin dependencias de proveedores concretos.
- La ejecución está desacoplada mediante un **bus de eventos**: los actores (ejecutores, el observador, la supervisión humana) se comunican publicando y consumiendo eventos, sin bloquearse jamás unos a otros. Esto implementa el HOTL asíncrono que exige R2.
- La lógica específica de cada proveedor (Claude, Copilot, OpenCode, Codex) vive en **adaptadores** tras la interfaz `IModelProvider` (patrón Adapter), de modo que añadir un proveedor jamás toca el núcleo.
- La validación de calidad y los tests (unitarios/integración/E2E) se externalizan en **fuentes de criterios** por proyecto, ejecutados por el framework de validación, no incrustados en el núcleo.

## Alternativas rechazadas

- **Orquestación monolítica síncrona**: acopla la ejecución a cada llamada y convierte la intervención humana o el observador en cuellos de botella.
- **Usar un orquestador existente**: suficiente para prototipar, pero choca con el requisito de originalidad del código y con el agnosticismo total.

## Consecuencias

- **Positivas**: un núcleo pequeño y auditable; agentes y humanos se integran como simples publicadores/consumidores de eventos; los adaptadores y validadores son intercambiables.
- **Negativas**: la EDA añade complejidad de trazabilidad (los eventos deben correlacionarse por contrato) y exige persistencia del estado de eventos desde el primer día.
- **Mitigación**: cada evento lleva `contract_id` como clave de correlación, y el Watchtower audita el flujo completo.
