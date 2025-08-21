# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

foreach icon : quake_icons_22
  custom_target(
    icon['name'] + '.png',
    build_by_default : true,
    input : icon['png'],
    output : icon['name'] + '.png',
    command : [
      'convert',
      '-bordercolor', 'Transparent',
      '-border', '1x1',
      '@INPUT@',
      '@OUTPUT@',
    ],
    env: inkscape_env,
    install : true,
    install_dir : get_option('datadir') / 'icons' / 'hicolor' / '24x24' / 'apps',
  )
endforeach
