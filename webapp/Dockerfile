FROM --platform=$BUILDPLATFORM python:3.12-slim AS web-deps

RUN pip install --no-cache-dir --target /python-deps flask==3.0.3 && \
    find /python-deps -name '*.so' -delete


FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/opt/python-deps

COPY --from=web-deps /python-deps /opt/python-deps
# taken from https://raw.githubusercontent.com/pytorch/hub/c7895df70c7767403e36f82786d6b611b7984557/imagenet_classes.txt
COPY webapp/src/data/imagenet_classes.txt /opt/mv2-imx93/imagenet_classes.txt
COPY --from=pte_artifacts /artifacts/mv2_ethosu65_256.pte /opt/mv2-imx93/mv2_ethosu65_256.pte
COPY webapp/src/app.py .
COPY webapp/src/templates/ templates/
COPY webapp/src/static/ static/

EXPOSE 3000

CMD ["python", "app.py"]
