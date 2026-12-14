# A stand-in for Raspberry Pi OS (Debian 13 "trixie", arm64) with systemd, to try the installer without a Pi.
# It cannot test the screen, touch or speaker. Build and run: deploy/test/run.sh
FROM debian:trixie
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      systemd systemd-sysv dbus sudo ca-certificates curl openssh-client python3 python3-venv python3-pip \
      iproute2 procps labwc seatd xwayland xz-utils \
    && apt-get clean && rm -rf /var/lib/apt/lists/*
RUN useradd -m -s /bin/bash -G sudo pi && echo 'pi ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/pi \
    && systemctl mask getty@tty1.service systemd-logind.service console-getty.service >/dev/null 2>&1 || true
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
