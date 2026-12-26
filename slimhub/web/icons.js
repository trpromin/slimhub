/* SVG-иконки. Каждая функция возвращает содержимое <svg viewBox="0 0 24 24"> для htm.
   Стиль один для всех: контур 1.7, скруглённые концы, без заливки (stroke задаёт место вызова). */
(function () {
  const { html } = window.htmPreact;

  const tile = {
    // медиасервер: сервер с кнопкой воспроизведения (Jellyfin, Plex, Emby)
    mediaserver: () => html`<rect x="3" y="3" width="18" height="11" rx="2"/><path d="M10.5 6.2v4.6l3.8-2.3z"/><rect x="3" y="16" width="18" height="5" rx="1.5"/><path d="M7 18.5h.01M11 18.5h6"/>`,
    film: () => html`<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>`,
    tv: () => html`<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8M12 17v4"/>`,
    music: () => html`<path d="M9 18V5l11-2v13"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>`,
    photo: () => html`<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-8 8"/>`,
    book: () => html`<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 21V5M19 19v2H6"/>`,
    globe: () => html`<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>`,
    download: () => html`<path d="M12 4v11M7 10l5 5 5-5"/><path d="M4 17v2a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-2"/>`,
    cloud: () => html`<path d="M7 18h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 18z"/>`,
    folder: () => html`<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>`,
    doc: () => html`<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>`,
    home: () => html`<path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z"/>`,
    shield: () => html`<path d="M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/>`,
    key: () => html`<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M15 8l2 2"/>`,
    chart: () => html`<path d="M4 20V4M4 20h16"/><path d="M8 16l4-5 3 3 5-6"/>`,
    chat: () => html`<path d="M5 5h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H10l-5 4v-4H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z"/>`,
    code: () => html`<path d="M9 8l-4 4 4 4M15 8l4 4-4 4M13 6l-2 12"/>`,
    game: () => html`<rect x="2" y="7" width="20" height="11" rx="4"/><path d="M7 11v3M5.5 12.5h3M15 12h.01M18 11h.01M17 14h.01"/>`,
    spark: () => html`<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 16l.7 2.3L22 19l-2.3.7L19 22l-.7-2.3L16 19l2.3-.7z"/>`,
    mail: () => html`<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>`,
    tool: () => html`<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>`,
    apps: () => html`<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/>`,
    server: () => html`<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>`,
    link: () => html`<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>`,
    term: () => html`<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>`,
    add: () => html`<path d="M12 5v14M5 12h14"/>`,
    play: () => html`<rect x="2.5" y="5" width="19" height="14" rx="4"/><path d="M10 9.2v5.6l4.8-2.8z"/>`
  };

  // Значки для выбора в окне «Ярлык» (порядок показа) и подписи к ним.
  const tileChoices = [
    ['mediaserver', 'Медиасервер'], ['film', 'Кино'], ['tv', 'Сериалы, ТВ'], ['music', 'Музыка'], ['photo', 'Фото'], ['book', 'Книги'],
    ['globe', 'Браузер, сеть'], ['download', 'Загрузки'], ['cloud', 'Облако'], ['folder', 'Файлы'], ['doc', 'Документы'],
    ['home', 'Умный дом'], ['shield', 'Защита'], ['key', 'Пароли'], ['chart', 'Мониторинг'], ['chat', 'Общение'],
    ['code', 'Разработка'], ['game', 'Игры'], ['spark', 'ИИ'], ['mail', 'Почта'], ['tool', 'Утилиты'],
    ['apps', 'Приложения'], ['server', 'Сервер'], ['link', 'Ссылка'], ['term', 'Терминал'], ['play', 'Видео']
  ];

  // Вид приложения Runtipi по его значку — название ярлыка (или подпись, если таких приложений несколько).
  // Коротко: название в плитке должно помещаться в одну строку (до ~13 букв).
  const appSub = {
    mediaserver: 'Медиасервер', film: 'Кино', tv: 'Сериалы и ТВ', music: 'Музыка', photo: 'Фото и видео', book: 'Библиотека',
    globe: 'Веб-сервис', download: 'Загрузки', cloud: 'Облако', folder: 'Файлы', doc: 'Документы',
    home: 'Умный дом', shield: 'Защита сети', key: 'Пароли', chart: 'Мониторинг', chat: 'Общение',
    code: 'Разработка', game: 'Игры', spark: 'ИИ', mail: 'Почта', tool: 'Утилита',
    apps: 'Приложение Runtipi', server: 'Сервер', link: 'Веб-сервис', term: 'Терминал'
  };
  // Полное название приложения для подписи, если в магазине оно короче принятого («Jellyfin» → «Jellyfin Server»).
  const APP_TITLE = { jellyfin: 'Jellyfin Server', plex: 'Plex Media Server', emby: 'Emby Server' };
  const appTitle = (id, name) => APP_TITLE[id] || name || id;

  // Значок для приложения Runtipi: сначала по id (известные приложения), затем по категории магазина.
  const BY_APP = {
    mediaserver: 'jellyfin plex emby',
    film: 'radarr overseerr jellyseerr ombi bazarr kodi stremio',
    tv: 'sonarr tvheadend threadfin xteve tdarr',
    music: 'navidrome lidarr airsonic-advanced funkwhale beets koel jellyfin-vue-music',
    photo: 'immich photoprism librephotos piwigo lychee pigallery2',
    book: 'kavita komga calibre-web audiobookshelf readarr bookstack wikijs outline docmost',
    download: 'qbittorrent transmission transmission-vpn deluge sabnzbd nzbget prowlarr jackett flood pyload metube',
    cloud: 'nextcloud nextcloud-mini syncthing seafile owncloud ocis',
    folder: 'filebrowser filegator',
    doc: 'paperless-ngx stirling-pdf onlyoffice collabora',
    home: 'homeassistant home-assistant node-red zigbee2mqtt esphome homebridge mosquitto homepage homarr dashy',
    shield: 'adguard pihole crowdsec authelia authentik wireguard wg-easy tailscale',
    key: 'vaultwarden bitwarden passbolt',
    chart: 'grafana uptime-kuma netdata glances beszel prometheus firefly-iii actual-budget scrutiny',
    chat: 'matrix-conduit synapse element mattermost rocketchat',
    code: 'gitea forgejo code-server gitlab',
    game: 'romm minecraft-server crafty',
    spark: 'ollama-cpu ollama-nvidia ollama-amd open-webui localai',
    mail: 'roundcube snappymail'
  };
  const APP_ICON = {};
  Object.entries(BY_APP).forEach(([icon, ids]) => ids.split(' ').forEach(id => { APP_ICON[id] = icon; }));
  const BY_CATEGORY = {
    media: 'film', photography: 'photo', music: 'music', books: 'book', data: 'cloud', social: 'chat',
    development: 'code', automation: 'home', security: 'shield', finance: 'chart', ai: 'spark',
    network: 'globe', gaming: 'game', utilities: 'tool'
  };
  function appIcon(id, categories) {
    if (APP_ICON[id]) return APP_ICON[id];
    for (const c of categories || []) if (BY_CATEGORY[c]) return BY_CATEGORY[c];
    return 'apps';
  }

  // Погода: облако из прототипа плюс варианты по коду WMO от Open-Meteo.
  const weather = {
    clear: () => html`<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>`,
    partly: () => html`<path d="M8 3v1.5M3.5 8H2M4.3 4.3l1 1M12.5 5.5a4 4 0 0 0-6.9 3.2"/><path d="M9 20h9a3.5 3.5 0 0 0 .4-7 5 5 0 0 0-9.6 1.2A3 3 0 0 0 9 20z"/>`,
    cloud: () => html`<path d="M7 18h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 18z"/>`,
    fog: () => html`<path d="M7 13h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 13z"/><path d="M4 17h16M6 21h12"/>`,
    rain: () => html`<path d="M7 15h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 15z"/><path d="M8 18l-1 3M12 18l-1 3M16 18l-1 3"/>`,
    snow: () => html`<path d="M7 15h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 15z"/><path d="M8 19h.01M12 21h.01M16 19h.01M10 22h.01M14 22h.01"/>`,
    storm: () => html`<path d="M7 15h10a4 4 0 0 0 .5-8 6 6 0 0 0-11.5 1.5A3.5 3.5 0 0 0 7 15z"/><path d="M13 15l-2 3.5h3L12 22"/>`
  };

  window.SlimhubIcons = { tile, tileChoices, appIcon, appSub, appTitle, weather };
})();
