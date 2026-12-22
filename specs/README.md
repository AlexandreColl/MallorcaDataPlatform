# Especificaciones

Una funcionalidad empieza aquí, antes que el código: qué se quiere y por qué (`spec.md`), cómo se va a hacer
(`plan.md`) y en qué pasos (`tasks.md`). El código y los tests se escriben contra esos criterios, y un test
comprueba que cada criterio de una especificación terminada tiene un test que lo cita (`tests/test_specs.py`).

## Cuándo

- **Sí:** una fuente nueva, un endpoint, un mart o un dashboard nuevos, o un bloque de trabajo que cambia cómo se
  usa algo.
- **No:** un arreglo, un refactor sin cambio de comportamiento, docs o dependencias. Basta con el PR y su test.

Una especificación no sustituye a un [ADR](../docs/adr/README.md). El ADR guarda una decisión que dura más que la
funcionalidad (por qué Postgres, por qué una fuente caída no es un fallo). La especificación describe una funcionalidad
y queda como registro de lo que se acordó.

## Flujo

1. Copia `_template/` a `NNN-nombre-corto/`: el siguiente número libre, con tres cifras, y el nombre en minúsculas
   con guiones.
2. Escribe `spec.md` y déjala en **Borrador** hasta que no queden preguntas abiertas. Entonces pasa a **Aceptada**.
3. Escribe `plan.md`. Repasa la [constitución](../docs/constitution.md): si el plan rompe un principio, lo dice y
   el PR trae el ADR que lo cambia.
4. Parte el trabajo en `tasks.md`. Cada tarea se puede revisar sola y dice qué criterios cubre.
5. Cada PR enlaza su especificación, y sus tests citan los criterios que comprueban:

   ```python
   @pytest.mark.spec("007/C2")
   def test_a_station_moved_keeps_its_history(): ...
   ```

   ```yaml
   data_tests:
     - unique:
         config: {meta: {spec: "007/C3"}}
   ```

6. Cuando lo último se fusiona, el estado pasa a **Hecha**. Desde ese momento, `tests/test_specs.py` exige un test
   por criterio. Una especificación que se abandona queda como **Descartada**, con el motivo.

## Criterios de aceptación

- Se numeran dentro de su especificación (`C1`, `C2`...) y se citan con el número de esta delante (`007/C2`).
- Se escriben desde fuera, como algo que se puede comprobar: *una estación reubicada conserva sus días anteriores*,
  no *añadir un snapshot*.
- Un criterio que no se puede automatizar lleva `(manual)` y dice cómo se comprueba. El test no se lo exige.
- Si cambia un criterio de una especificación hecha, se cambia aquí en el mismo PR que cambia el código.
