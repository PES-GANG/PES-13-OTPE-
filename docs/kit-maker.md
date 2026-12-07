# Kits de kitserver 13: números, letras y mapa 3D

Pendiente de copiar a pes-2013-conocimietnos. Medido sobre `GDB\uni\EPL\Arsenal\pa`; falta confirmar en el juego.

## numbers.png (512×256, 8 bits con paleta y transparencia)
| Parte | Posición | Celda | Orden |
|---|---|---|---|
| Número de la espalda | x 0-320, y 0-256 | 64×128 | 0-4 arriba, 5-9 abajo |
| Número del pecho (deducido por el color) | x 320-480, y 0-128 | 32×64 | igual |
| Número del short (deducido por el color) | x 320-480, y 128-256 | 32×64 | igual |

## font.png (256×64)
Fila 1 (y 0-31) A-N, fila 2 (y 32-63) O-Z y ".". Cada letra va en un rango fijo de x (casi igual al de PES 6),
ver `LETTERS` en `pes13otpe/kitmaker.py`. La tinta va aproximadamente entre y 8 y 28 de cada fila.

## config.txt
Claves y rangos en `kitserver\doc\manual.html`, sección 6.3 (`name.*`, `number.*`, `front.number.*`,
`shorts.number.*`). `front.number.show` solo vale para selecciones.

## Calcetines y mangas (suposición del modelo 3D)
En el kit del Arsenal el calcetín derecho está espejado respecto del izquierdo; el frente cae a un cuarto de cada
mitad. En las mangas se supone que el centro de cada franja queda arriba del brazo.
