cmake_minimum_required(VERSION 3.13)

set(PICO_BOARD pico2 CACHE STRING "Board type")
set(PICO_PLATFORM rp2350-arm-s CACHE STRING "Platform")

include(pico_sdk_import.cmake)
project(most_sniffer C CXX ASM)
set(CMAKE_C_STANDARD 11)
pico_sdk_init()

add_executable(most_sniffer sniffer.c)
pico_generate_pio_header(most_sniffer ${CMAKE_CURRENT_LIST_DIR}/sampler.pio)

# Kod bezi cely z RAM: po pretaktovani se nesaha na flash.
pico_set_binary_type(most_sniffer copy_to_ram)

target_compile_definitions(most_sniffer PRIVATE
    SYS_KHZ=300000
    CFG_TUD_CDC_TX_BUFSIZE=4096
    CFG_TUD_CDC_RX_BUFSIZE=256
    PICO_STDIO_USB_STDOUT_TIMEOUT_US=2000000
)
target_link_libraries(most_sniffer pico_stdlib hardware_pio hardware_dma hardware_clocks hardware_vreg)
pico_enable_stdio_usb(most_sniffer 1)
pico_enable_stdio_uart(most_sniffer 0)
pico_add_extra_outputs(most_sniffer)
