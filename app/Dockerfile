FROM --platform=$BUILDPLATFORM python:3.12-slim AS web-deps

ADD https://raw.githubusercontent.com/pytorch/hub/master/imagenet_classes.txt /imagenet_classes.txt

RUN pip install --no-cache-dir --target /python-deps flask==3.0.3 && \
    find /python-deps -name '*.so' -delete


FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/opt/python-deps

COPY --from=web-deps /python-deps /opt/python-deps
COPY --from=web-deps /imagenet_classes.txt /opt/mv2-imx93/imagenet_classes.txt
COPY --from=pte_artifacts /artifacts/mv2_ethosu65_256.pte /opt/mv2-imx93/mv2_ethosu65_256.pte
COPY --from=runner_artifacts /artifacts/executorch_runner_cm33.elf /opt/mv2-imx93/executorch_runner_cm33.elf
COPY app/src/app.py .
COPY app/src/templates/ templates/
COPY app/src/static/ static/

EXPOSE 3000

CMD ["python", "app.py"]
