#!/bin/sh
# Sestaveni firmware bez sudo. Toolchain a SDK v ~/toolchains (viz README).
set -e
cd "$(dirname "$0")"
TC=${ARM_TOOLCHAIN:-$(ls -d "$HOME"/toolchains/arm-gnu-toolchain-*-arm-none-eabi 2>/dev/null | tail -1)}
export PICO_SDK_PATH=${PICO_SDK_PATH:-$HOME/toolchains/pico-sdk}
export PICO_TOOLCHAIN_PATH="$TC"
export PATH="$TC/bin:$PATH"
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release >/dev/null
nice -n 10 taskpolicy -b cmake --build build -j 4
cp build/most_sniffer.uf2 ../most_sniffer.uf2
arm-none-eabi-size build/most_sniffer.elf
echo "hotovo: $(cd .. && pwd)/most_sniffer.uf2"
