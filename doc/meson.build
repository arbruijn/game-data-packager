# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

install_man(
  'doom2-masterlevels.6',
  'game-data-packager.6',
  'etqw.6',
  'etqw-dedicated.6',
  'quake2.6',
  'quake2-server.6',
  'quake3.6',
  'quake3-server.6',
  'quake4.6',
  'quake4-dedicated.6',
  'quake.6',
  'quake-server.6',
)

if meson.version().version_compare('>=0.58')
  install_man(
    'game-data-packager.fr.6',
    locale : 'fr',
  )
else
  install_data(
    'game-data-packager.fr.6',
    install_dir : get_option('mandir') / 'fr' / 'man6',
    rename : 'game-data-packager.6',
  )
endif
