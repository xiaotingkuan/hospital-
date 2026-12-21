FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN sed -i 's|https\?://deb.debian.org|https://mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=30 update \
    && apt-get -o Acquire::Retries=2 -o Acquire::https::Timeout=30 install -y --no-install-recommends openssh-server \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/sh tunnel \
    && password="$(od -An -tx1 -N32 /dev/urandom | tr -d ' \n')" \
    && printf 'tunnel:%s\n' "$password" | chpasswd \
    && mkdir -p /run/sshd /tunnel
COPY sshd_config /etc/ssh/hospital_sshd_config
EXPOSE 2222
CMD ["/usr/sbin/sshd", "-D", "-e", "-f", "/etc/ssh/hospital_sshd_config"]
