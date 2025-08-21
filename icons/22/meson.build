# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

quake_icons_22 = []

foreach icon : quake_icons
  if icon['name'] == 'quake4'
    layer = 'layer-quake4-32'
  else
    layer = 'layer-' + icon['game'] + '-22'
  endif

  quake_icons_22 += {
    'name' : icon['name'],
    'png' : custom_target(
      icon['name'] + '.png',
      build_by_default : true,
      input : icon['svg'],
      output : icon['name'] + '.png',
      command : [
        'inkscape',
        '--export-area=0:0:22:22',
        '--export-width=22',
        '--export-height=22',
        '--export-id=' + layer,
        '--export-id-only',
        '--export-filename=@OUTPUT@',
        '@INPUT@',
      ],
      env: inkscape_env,
      install : true,
      install_dir : get_option('datadir') / 'icons' / 'hicolor' / '22x22' / 'apps',
    ),
  }
endforeach
