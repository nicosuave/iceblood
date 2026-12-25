# Releasing to PyPI

A version on PyPI can't be replaced, only followed by a new one.

1. Set the version in `pkg/version/version.blood`, and merge that with `[wheels]` in the commit message. The [release builds workflow](../.github/workflows/wheels.yml) builds and checks a wheel on each system.
2. Download the wheels: `gh run download RUN -R nicosuave/iceblood -p 'wheel-*' -D wheels`.
3. Look at them: `python -m twine check --strict wheels/*/*.whl`, and `unzip -l` for the engine, `LICENSE` and `THIRD_PARTY_NOTICES.md`.
4. Upload them with a PyPI token in `TWINE_PASSWORD`: `TWINE_USERNAME=__token__ python -m twine upload wheels/*/*.whl`.
5. Check the release: `pip install iceblood==VERSION` in a new environment, then `python tests/python/check.py --installed`.
