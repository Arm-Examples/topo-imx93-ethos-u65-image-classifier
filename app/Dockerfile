# Should we be setting $BUILDPLATFORM here - is pip slow when emulated on x86? Don't we want aarch64 deps?
FROM --platform=$BUILDPLATFORM python:3.12-slim AS web-deps

# Why do we need to delete the .so files? 
# if it's because they're invalid for the platform arch removing BUILDPLATFORM should fix
RUN pip install --no-cache-dir --target /python-deps flask==3.0.3 && \
    find /python-deps -name '*.so' -delete


FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/opt/python-deps

# is install flask expensive enough to justify doing in a separate stage?
COPY --from=web-deps /python-deps /opt/python-deps
# taken from https://raw.githubusercontent.com/pytorch/hub/c7895df70c7767403e36f82786d6b611b7984557/imagenet_classes.txt
# nit: should we be checking this into the repo instead of downloading at runtime?
COPY app/src/data/imagenet_classes.txt /opt/mv2-imx93/imagenet_classes.txt
COPY --from=pte_artifacts /artifacts/mv2_ethosu65_256.pte /opt/mv2-imx93/mv2_ethosu65_256.pte
COPY app/src/app.py .
COPY app/src/templates/ templates/
COPY app/src/static/ static/

EXPOSE 3000

CMD ["python", "app.py"]
