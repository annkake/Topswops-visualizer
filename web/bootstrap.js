// A classic deferred script can report errors even if an ES module fails to load.
(async () => {
  const startup = document.getElementById('startupStatus');
  try {
    const app = await import('./app.js?v=20261205-search1');
    await app.initialize();
    startup.hidden = true;
  } catch (error) {
    startup.textContent = '起動エラー：JavaScript を読み込めませんでした。web/ フォルダを含めて配布ファイルを配置し、Ctrl+F5 で再読み込みしてください。詳細は開発者ツールの Console を確認してください。';
    console.error('Topswops startup failed:', error);
  }
})();
