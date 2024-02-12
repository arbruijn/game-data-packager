# Copyright 2022 Simon McVittie
# SPDX-License-Identifier: FSFAP

install_data(
  'game-data-packager.conf',
  install_dir : get_option('sysconfdir'),
)

install_data(
  '3drealms-mirrors',
  'apogee-mirrors',
  'gentoo-distfiles-mirrors',
  'idgames-mirrors',
  'idstuff-mirrors',
  'lgeneral-mirrors',
  'lokigames-mirrors',
  'oldunreal-mirrors',
  'rtcw-mirrors',
  'spear-of-destiny-mirrors',
  'theme-hospital-mirrors',
  'tyrian-mirrors',
  install_dir : get_option('sysconfdir') / 'game-data-packager',
)

subdir('apparmor.d')
