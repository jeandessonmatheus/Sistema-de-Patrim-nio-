(function () {
  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem('planet-theme', theme);
    document.querySelectorAll('.app-theme-toggle i').forEach(function (icon) {
      icon.className = theme === 'dark' ? 'bi bi-sun me-1' : 'bi bi-moon-stars me-1';
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    var savedTheme = localStorage.getItem('planet-theme') || 'light';
    applyTheme(savedTheme);
    document.body.classList.add('page-loaded');

    document.querySelectorAll('.app-theme-toggle').forEach(function (button) {
      button.addEventListener('click', function () {
        applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
      });
    });

    if (window.bootstrap) {
      document.querySelectorAll('[title]').forEach(function (el) {
        if (!window.bootstrap.Tooltip.getInstance(el)) {
          new window.bootstrap.Tooltip(el);
        }
      });
    }

    var sidebar = document.getElementById('sidebarMenu');
    if (sidebar) {
      document.querySelectorAll('#sidebarMenu .nav-link').forEach(function (link) {
        link.addEventListener('click', function () {
          if (window.innerWidth < 768 && sidebar.classList.contains('show') && window.bootstrap) {
            window.bootstrap.Collapse.getOrCreateInstance(sidebar, { toggle: false }).hide();
          }
        });
      });
    }

    document.querySelectorAll('table').forEach(function (table) {
      if (!table.classList.contains('modern-table')) {
        table.classList.add('modern-table');
      }
      if (!table.parentElement || !table.parentElement.classList.contains('table-responsive')) {
        var wrapper = document.createElement('div');
        wrapper.className = 'table-responsive';
        table.parentNode.insertBefore(wrapper, table);
        wrapper.appendChild(table);
      }
    });

    document.querySelectorAll('form').forEach(function (form) {
      form.addEventListener('submit', function () {
        var button = form.querySelector('button[type="submit"]');
        if (!button || button.dataset.loadingBound === '1') return;
        button.dataset.loadingBound = '1';
        setTimeout(function () {
          button.dataset.loadingBound = '';
        }, 2500);
      });
    });
  });
})();
