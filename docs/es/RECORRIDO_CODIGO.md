# Recorrido por el código: diez paradas en Home Radar

[In English](../CODE_TOUR.md)

Para estudiantes y para quien quiera aprender de un programa real. Cada parada explica una sola
idea, señala los archivos exactos y termina con un ejercicio corto. Puedes hacerlas en cualquier
orden; las tres primeras van juntas. La mayoría toma de diez a veinte minutos.

Conviene saber un poco de Python. La parada 10 también usa JavaScript. Ninguna necesita una red
doméstica. El código y sus comentarios están en inglés, como en casi todos los proyectos.

**Prepárate.** Necesitas Python 3.11 o más nuevo y, la primera vez,
[Node.js](https://nodejs.org/es/download) 20 o más nuevo. Desde la carpeta del proyecto:

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/python scripts/demo.py
```

En Windows escribe `python` en lugar de `python3`, y `.venv\Scripts\python` en lugar de
`.venv/bin/python` (también `.venv\Scripts\pip` en lugar de `.venv/bin/pip`).

Deja la demostración abierta en una terminal y trabaja en otra. Cuando un ejercicio muestra
Python, abre `.venv/bin/python` en la carpeta del proyecto y escríbelo ahí. No puedes romper
nada: `git checkout .` descarta tus cambios. (Conviene saberlo antes de empezar, porque también
descarta los que querías conservar.)

## 1. El viaje de una búsqueda

Cuando abres un sitio web, tu teléfono primero pregunta "¿cuál es la dirección de
`example.com`?". Home Radar es el programa que responde. Todo lo que bloquea lo bloquea aquí,
respondiendo "ese sitio no existe".

- [`backend/dns/proxy.py`](../../backend/dns/proxy.py): sigue `_udp_loop` (llega un paquete),
  `_handle`, `_prepare` (¿quién pregunta y tiene permiso?), `_resolve` (preguntar afuera o usar
  la memoria), `_finish` y `_send_udp`. `_record` lo anota para el panel.
- [El recorrido de una búsqueda](../ARCHITECTURE.md#request-flow-one-dns-query), en un diagrama.

**Ejercicio.** Pregúntale a la demostración por un nombre bloqueado con
`dig -p 5354 @127.0.0.1 doubleclick.net` o, si no tienes `dig`, con la línea de Python de abajo.
(Si el puerto 5354 estaba ocupado, la demostración usa otro; la página Protección lo muestra.)
La respuesta contiene el nombre `blocked.homeradar.invalid`. Encuentra la función que lo pone
ahí y averigua para qué sirve: ¿qué otro archivo lo busca?

```bash
.venv/bin/python -c "from dnslib import DNSRecord; print(DNSRecord.parse(DNSRecord.question('doubleclick.net').send('127.0.0.1', 5354)))"
```

## 2. Un solo lugar que decide

Una casa tiene muchas reglas y pueden contradecirse: una hora de dormir, un sitio permitido, una
lista de bloqueo. Si cada parte del programa decidiera por su cuenta, el registro y la pantalla
dirían cosas distintas. Por eso hay una sola función, `decide()`, con las reglas en un orden fijo.

- [`backend/dns/decision.py`](../../backend/dns/decision.py): lee `decide()` de arriba abajo. No
  solo devuelve sí o no, también el motivo, y eso es lo que muestra el panel.
- [`frontend/src/components/DecisionSteps.jsx`](../../frontend/src/components/DecisionSteps.jsx):
  las mismas reglas como preguntas que una familia puede leer, en **Protección**, Revisar un sitio web.
- [`tests/test_decision_matrix.py`](../../tests/test_decision_matrix.py): las combinaciones,
  escritas como pruebas.

**Ejercicio.** Predice la respuesta antes de correr esto. El internet del dispositivo está en
pausa, pero el sitio está en su lista de permitidos. ¿Quién gana y qué línea lo decide?

```python
from backend.dns.decision import QueryContext, decide
decide(QueryContext("example.com", policy={"internet_enabled": False, "allowed_domains": ["example.com"]}))
```

## 3. Buscar rápido entre un millón de nombres

Las listas de bloqueo tienen cientos de miles de entradas. Una laptop vieja tiene que revisarlas
en mucho menos tiempo del que podrías notar. El truco es un `set` (conjunto): buscar algo en él
tarda más o menos lo mismo con diez entradas que con un millón.

- [`backend/dns/blocklists.py`](../../backend/dns/blocklists.py): `parse_blocklist` acepta varios
  formatos de archivo, y `query_suffixes` convierte `a.b.example.com` en los pocos nombres que
  vale la pena buscar.
- [`backend/dns/category_lists.py`](../../backend/dns/category_lists.py): una lista por cada tipo
  de sitio y de dónde viene cada una.

**Ejercicio.** ¿Cuáles de estas líneas terminan en el conjunto y en qué forma? ¿Por qué falta
`localhost`? Después usa `query_suffixes("a.b.ads.example.com")` para explicar por qué bloquear
`ads.example.com` también bloquea todo lo que cuelga de él, pero no `example.com`.

```python
from backend.dns.blocklists import parse_blocklist
parse_blocklist("""
0.0.0.0 ads.example.com
||tracker.example.net^
*.spy.example.org
127.0.0.1 localhost
""")
```

## 4. Un rastreador disfrazado

Un sitio puede decir "`metrics.shop.example` es solo otro nombre de `tracker.example`". Si
revisas únicamente el primer nombre, el rastreador entra. Por eso Home Radar también revisa los
nombres a los que apunta una respuesta, con el mismo `decide()` de la parada 2.

- [`backend/dns/cache.py`](../../backend/dns/cache.py): `alias_targets` reúne esos nombres.
- [`backend/dns/proxy.py`](../../backend/dns/proxy.py): `_screen_aliases` y `_alias_decision` los
  juzgan. Lee qué pasa cuando la propia familia permitió el primer nombre.
- [`SECURITY.md`](../../SECURITY.md#fixed) lo menciona como `DNS-FZ-13`: era un hueco real, y lo
  encontró un programa que manda mensajes raros a propósito.

**Ejercicio.** Haz que `alias_targets` devuelva `()` de inmediato, como si esta protección no
existiera, y corre las pruebas de abajo. Lee los nombres de las que fallan: describen lo que
acabas de romper. Después deshazlo.

```bash
.venv/bin/python -m pytest tests/fuzz/test_dns_fuzz_regressions.py -k cname
```

## 5. Cómo recibe su nombre un dispositivo

Un teléfono casi nunca dice "soy un teléfono". Home Radar junta pistas (quién fabricó el chip de
red, qué servicios ofrece, cómo se llama a sí mismo), le da puntos a cada una y dice qué tan
seguro está. Cuando las pistas son débiles, la respuesta honesta es "desconocido".

- [`backend/discovery/device_fingerprint.py`](../../backend/discovery/device_fingerprint.py):
  `classify_details` suma los puntos.
- [`backend/discovery/classifier_data.py`](../../backend/discovery/classifier_data.py): las
  pistas, en tablas sencillas que puedes ampliar.
- [`backend/discovery/naming.py`](../../backend/discovery/naming.py) y
  [`backend/insights/naming.py`](../../backend/insights/naming.py): cuál de varios nombres mostrar.

**Ejercicio.** Compara estos tres. ¿Por qué el primero se rinde aunque lo fabrica Amazon, y qué
significan los números del último? Después busca en tu casa un dispositivo que las tablas no
conozcan y agrega una regla y una prueba para él en
[`tests/test_classifier.py`](../../tests/test_classifier.py).

```python
from backend.discovery.device_fingerprint import classify_details
classify_details("Amazon Technologies Inc.", None, [])
classify_details("Amazon Technologies Inc.", "kindle-fire", [])
classify_details("Hewlett Packard", None, [631, 9100])
```

## 6. La hora de dormir, y por qué los relojes son difíciles

"Sin conexión de 9 p. m. a 7 a. m." parece fácil hasta que notas que 7 es menor que 21, que las
2 a. m. del sábado todavía son de la noche del viernes y que los relojes cambian dos veces al año.

- [`backend/dns/policy.py`](../../backend/dns/policy.py): `in_window` tiene tres líneas y resuelve
  la medianoche. `active_span` se ocupa de las noches de escuela y los fines de semana.
- [`backend/family.py`](../../backend/family.py): `compute_pause_until` decide cuándo termina
  "hasta mañana".

**Ejercicio.** En papel, calcula `in_window(time(21), time(7), now)` para las 11 p. m., las
6:59 a. m., las 7 a. m. y el mediodía. Compruébalo con `from datetime import time` y
`from backend.dns.policy import in_window`. ¿Qué devuelve cuando el inicio y el final son
iguales, y qué función se asegura de que eso nunca pase?

## 7. Una calificación que puedes discutir

Muchos productos muestran una puntuación que nadie puede explicar. Aquí cada punto perdido tiene
un motivo, y la página dice qué haría falta para recuperarlo.

- [`backend/monitor/household_grade.py`](../../backend/monitor/household_grade.py): las reglas
  están en el comentario del inicio; `household_grade()` las sigue.
- [`backend/monitor/trust_scoring.py`](../../backend/monitor/trust_scoring.py): `score_device`
  hace lo mismo para un dispositivo.
- [Cómo se calculan las puntuaciones](../TRUST_SCORE.md) lo dice en palabras (en inglés).
- [`tests/test_score_properties.py`](../../tests/test_score_properties.py) revisa promesas en
  lugar de ejemplos, como "los puntos siempre suman bien".

**Ejercicio.** Una casa tiene ocho dispositivos, dos que nadie ha revisado, y una alerta crítica
abierta. Todo lo demás está perfecto. ¿Qué letra recibe? ¿Es justo? Cambia los pesos a lo que te
parezca correcto, corre `.venv/bin/python -m pytest tests/test_household_grade.py` y lee qué
promesas rompe tu versión.

## 8. Notar lo que no es normal

Una cámara que de pronto envía muchos datos a las 3 a. m. merece una mirada. Ningún límite fijo
sirve para todos los dispositivos, así que Home Radar aprende el ritmo de cada uno con un *bosque
de aislamiento* (isolation forest). La idea: corta los datos en lugares al azar, una y otra vez.
Un punto apartado queda solo después de unos pocos cortes; uno normal necesita muchos.

- [`backend/monitor/habits.py`](../../backend/monitor/habits.py): la clase `IsolationForest` está
  escrita en Python puro, sin bibliotecas, para que puedas leerla completa. `features` convierte
  una hora en números, y `explain` pone el resultado en palabras.

**Ejercicio.** Enséñale 200 horas comunes y pregúntale por otras cuatro. Las dos últimas reciben
la misma puntuación aunque una es cien veces más grande. ¿Por qué? (Piensa dónde pueden caer los
cortes al azar.)

```python
import random
from backend.monitor.habits import IsolationForest
rng = random.Random(1)
usual = [[rng.gauss(10, 2), rng.gauss(5, 1)] for _ in range(200)]
forest = IsolationForest().fit(usual)
for hour in ([10, 5], [14, 7], [60, 20], [6000, 2000]):
    print(hour, round(forest.score(hour), 2))
```

## 9. Quién puede preguntar y quién no

Home Radar sabe qué sitios visita una familia. Otro dispositivo del Wi-Fi no debe poder leerlo. La
línea entre "puede" y "no puede" se llama frontera de confianza, y conviene que esté en un solo
lugar donde se pueda revisar.

- [`backend/security.py`](../../backend/security.py): cada solicitud pasa por
  `ApplianceSecurityMiddleware`. `authorization_decision` es la regla; `loopback_trusted` decide
  si una solicitud viene de verdad de la propia pantalla del aparato.
- [`backend/pairing.py`](../../backend/pairing.py): códigos de seis dígitos, y por qué no sirve
  adivinarlos.
- [`tests/test_trust_boundary_review.py`](../../tests/test_trust_boundary_review.py) pregunta en
  cada una de las direcciones como un desconocido, también en las que se agreguen el próximo año.
- [`SECURITY.md`](../../SECURITY.md#threat-model): contra qué protege esto y contra qué no (en
  inglés).

**Ejercicio.** Corre esto para `/devices`, `/health` y `/pair/local-token`, con cada combinación
de `local` y `token_valid`. Después calcula cuántos códigos puede probar un atacante en una hora
con los límites de `pairing.py` y compáralo con un millón de códigos posibles.

```python
from backend.security import authorization_decision
authorization_decision("/devices", local=False, token_valid=False)
```

## 10. Cómo pasa una frase al español

Muchas familias leen mejor en español que en inglés. En el código, cada frase está escrita en
inglés dentro de `t("...")`, y un diccionario guarda la versión en español. Si falta una
traducción, se ve el inglés y nada se rompe.

- [`frontend/src/lib/i18n.js`](../../frontend/src/lib/i18n.js): `t()` son solo unas líneas. `tc()`
  es para palabras que necesitan dos traducciones distintas.
- [`frontend/src/i18n/es/`](../../frontend/src/i18n/es/): los diccionarios.
- [`frontend/src/lib/backendText.js`](../../frontend/src/lib/backendText.js): las frases que escribe
  la parte de Python, con nombres y números adentro, se reconocen por su forma.
- [`frontend/src/i18n/dictionaries.test.js`](../../frontend/src/i18n/dictionaries.test.js) lee el
  propio programa y falla cuando una frase no tiene traducción.

**Ejercicio.** En [`frontend/src/pages/Traffic.jsx`](../../frontend/src/pages/Traffic.jsx) cambia
`t("Website lookups")` por `t("Website lookups today")`. En `frontend/`, corre `npm ci` una vez y luego
`npx vitest run src/i18n/dictionaries.test.js`. Lee el mensaje, agrega la traducción y haz que la
prueba pase. Reinicia la demostración con `--rebuild` para ver tu frase en los dos idiomas.

## A dónde ir después

- [Agregar una función](../ADDING_A_FEATURE.md) (en inglés) construye una pequeña, la hora de la cena, en cuatro archivos cortos.
- Escribe un cazador de errores: [`tests/fuzz/README.md`](../../tests/fuzz/README.md) describe los
  programas que encontraron la mayoría de los problemas corregidos en
  [`SECURITY.md`](../../SECURITY.md#fixed) (en inglés).
- Mira llegar los cambios en vivo: [`backend/api/websocket.py`](../../backend/api/websocket.py)
  los envía y
  [`frontend/src/hooks/useDashboardSocket.js`](../../frontend/src/hooks/useDashboardSocket.js) los
  recibe.
- Lee el [mapa completo del código](../ARCHITECTURE.md) y luego
  [envía tu primer cambio](../CONTRIBUTING.md) (los dos en inglés).
