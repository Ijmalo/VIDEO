# Instrucciones para trabajar en Visor Pericial

- **Versión**: cada vez que se cambie algo de la aplicación, sube el número de versión (petición de Lucas,
  19-12-2026). Hay que cambiarlo en `visorpericial/__init__.py` (`APP_VERSION`), en
  `packaging/visorpericial.spec` (`CFBundleShortVersionString`), en `README.md` y en la primera línea de
  `docs/LEEME.txt`, con sus novedades. Corrección: 0.11.0 → 0.11.1; funciones nuevas grandes: 0.12.0.
- **GitHub**: sube siempre los cambios a GitHub (commit y push a la rama de trabajo) al terminar cada
  cambio, con la versión ya actualizada.
- La interfaz y los textos van en español, en lenguaje claro.
- No hace falta la versión de Mac para procesadores Intel (descartada para siempre).
- Cada cambio va con sus pruebas en `tests/` y una entrada en `docs/desarrollo/SEGUIMIENTO.md`.
- **Ayuda**: la ayuda de la aplicación (`visorpericial/help.py`, F1) siempre ha de estar actualizada con los
  cambios y novedades de cada versión (petición de Lucas, 19-12-2026): revisa los apartados afectados y pon
  la sección «Novedades» y `NOVEDADES_VERSION` en la versión nueva (la prueba `test_help_is_up_to_date` lo
  comprueba).
