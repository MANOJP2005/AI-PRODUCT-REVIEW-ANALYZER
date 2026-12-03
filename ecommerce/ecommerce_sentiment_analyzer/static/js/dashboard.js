(function () {
  if (!window.Chart || !window.NEXAMART_ANALYTICS) return;
  const data = window.NEXAMART_ANALYTICS;

  Chart.defaults.font.family = '"DM Sans", sans-serif';
  Chart.defaults.color = '#607064';

  const sentimentEl = document.getElementById('sentimentChart');
  if (sentimentEl) {
    new Chart(sentimentEl, {
      type: 'doughnut',
      data: {
        labels: ['Positive', 'Neutral', 'Negative'],
        datasets: [{
          data: data.sentimentData,
          backgroundColor: ['#2e8b72', '#d8ad55', '#d76b66'],
          borderWidth: 0,
          hoverOffset: 6
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: '75%',
        plugins: { legend: { display: false } }
      }
    });
  }

  const ratingEl = document.getElementById('ratingDistChart');
  if (ratingEl) {
    new Chart(ratingEl, {
      type: 'bar',
      data: {
        labels: ['5 ★', '4 ★', '3 ★', '2 ★', '1 ★'],
        datasets: [{
          label: 'Reviews',
          data: data.ratingDist,
          backgroundColor: ['#244d3c', '#2e8b72', '#d8ad55', '#e38d58', '#d76b66'],
          borderRadius: 6
        }]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#edf0f2' } },
          y: { grid: { display: false } }
        }
      }
    });
  }

  const categoryEl = document.getElementById('categoryChart');
  if (categoryEl) {
    new Chart(categoryEl, {
      type: 'bar',
      data: {
        labels: data.categoryPerf.map(c => c.category),
        datasets: [
          {
            label: 'Positive %',
            data: data.categoryPerf.map(c => c.positive_pct),
            backgroundColor: '#2e8b72',
            borderRadius: 5,
            yAxisID: 'y'
          },
          {
            label: 'Avg Rating (×20)',
            data: data.categoryPerf.map(c => +(c.avg_rating * 20).toFixed(1)),
            backgroundColor: '#d8ad55',
            borderRadius: 5,
            yAxisID: 'y'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { usePointStyle: true, boxWidth: 7 } } },
        scales: {
          x: { grid: { display: false } },
          y: { beginAtZero: true, max: 100, grid: { color: '#edf0f2' } }
        }
      }
    });
  }

  const trendEl = document.getElementById('sentimentTrendChart');
  if (trendEl) {
    new Chart(trendEl, {
      type: 'line',
      data: {
        labels: data.trendDates,
        datasets: [
          {
            label: 'Positive',
            data: data.trendPositive,
            borderColor: '#2e8b72',
            backgroundColor: 'rgba(46, 139, 114, 0.12)',
            fill: true,
            tension: 0.3
          },
          {
            label: 'Neutral',
            data: data.trendNeutral,
            borderColor: '#d8ad55',
            backgroundColor: 'rgba(216, 173, 85, 0.08)',
            fill: false,
            tension: 0.3
          },
          {
            label: 'Negative',
            data: data.trendNegative,
            borderColor: '#d76b66',
            backgroundColor: 'rgba(215, 107, 102, 0.1)',
            fill: true,
            tension: 0.3
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { usePointStyle: true, boxWidth: 7 } } },
        scales: {
          x: { grid: { display: false } },
          y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#edf0f2' } }
        }
      }
    });
  }

  const activityEl = document.getElementById('reviewActivityChart');
  if (activityEl) {
    new Chart(activityEl, {
      type: 'bar',
      data: {
        labels: data.trendDates,
        datasets: [
          {
            label: 'Review Volume',
            data: data.activityCounts,
            backgroundColor: '#244d3c',
            borderRadius: 4,
            yAxisID: 'y'
          },
          {
            label: 'Avg Daily Rating',
            data: data.activityAvgRatings,
            type: 'line',
            borderColor: '#e59819',
            backgroundColor: '#e59819',
            tension: 0.3,
            yAxisID: 'y1'
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { usePointStyle: true, boxWidth: 7 } } },
        scales: {
          x: { grid: { display: false } },
          y: { beginAtZero: true, position: 'left', ticks: { precision: 0 }, grid: { color: '#edf0f2' } },
          y1: { beginAtZero: true, max: 5, position: 'right', grid: { display: false } }
        }
      }
    });
  }

  const productEl = document.getElementById('productChart');
  if (productEl) {
    new Chart(productEl, {
      type: 'bar',
      data: {
        labels: data.productLabels,
        datasets: [
          { label: 'Positive', data: data.productSentiments.map(x => x.Positive || 0), backgroundColor: '#2e8b72', borderRadius: 4 },
          { label: 'Neutral', data: data.productSentiments.map(x => x.Neutral || 0), backgroundColor: '#d8ad55', borderRadius: 4 },
          { label: 'Negative', data: data.productSentiments.map(x => x.Negative || 0), backgroundColor: '#d76b66', borderRadius: 4 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom', labels: { usePointStyle: true, boxWidth: 7 } } },
        scales: {
          x: { stacked: true, grid: { display: false }, ticks: { maxRotation: 30, minRotation: 0 } },
          y: { stacked: true, beginAtZero: true, ticks: { precision: 0 }, grid: { color: '#edf0f2' } }
        }
      }
    });
  }
})();
