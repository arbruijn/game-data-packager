# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

foreach icon : quake_icons
  if icon['name'] == 'quake4'
    layer = 'layer-quake4-32'
  else
    layer = 'layer-' + icon['game'] + '-16'
  endif

  custom_target(
    icon['name'] + '.png',
    build_by_default : true,
    input : icon['svg'],
    output : icon['name'] + '.png',
    command : [
      'inkscape',
      '--export-area=0:0:16:16',
      '--export-width=16',
      '--export-height=16',
      '--export-id=' + layer,
      '--export-id-only',
      '--export-filename=@OUTPUT@',
      '@INPUT@',
    ],
    env: inkscape_env,
    install : true,
    install_dir : get_option('datadir') / 'icons' / 'hicolor' / '16x16' / 'apps',
  )
endforeach
