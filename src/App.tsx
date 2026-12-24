import { useCallback, useEffect, useState } from 'react';
import { HomePage } from './pages/HomePage';
import { UploadPage } from './pages/UploadPage';
import { OrderReviewPage } from './pages/OrderReviewPage';
import { QueueTrackingPage } from './pages/QueueTrackingPage';
import { PrintOrderProvider } from './state/PrintOrderContext';

type AppView = 'home' | 'upload' | 'review' | 'track';

function getViewFromHash(): AppView {
  const hash = window.location.hash;
  if (hash === '#upload') return 'upload';
  if (hash === '#review') return 'review';
  if (hash === '#track' || hash.startsWith('#track?')) return 'track';
  return 'home';
}

export function App() {
  const [view, setView] = useState<AppView>(() => getViewFromHash());

  useEffect(() => {
    const handleHashChange = () => {
      setView(getViewFromHash());
    };
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  const navigateToUpload = useCallback(() => {
    if (window.location.hash !== '#upload') {
      window.location.hash = '#upload';
    }
    setView('upload');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, []);

  const navigateToReview = useCallback(() => {
    if (window.location.hash !== '#review') {
      window.location.hash = '#review';
    }
    setView('review');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, []);

  const navigateToTrack = useCallback((trackingId?: string) => {
    const targetHash = trackingId
      ? `#track?tid=${encodeURIComponent(trackingId)}`
      : '#track';
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
    setView('track');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, []);

  const navigateToHome = useCallback(() => {
    if (
      window.location.hash === '#upload' ||
      window.location.hash === '#review' ||
      window.location.hash === '#track' ||
      window.location.hash.startsWith('#track?')
    ) {
      window.history.pushState(null, '', window.location.pathname + window.location.search);
    }
    setView('home');
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, []);

  return (
    <PrintOrderProvider>
      {view === 'review' ? (
        <OrderReviewPage
          onBackToEdit={navigateToUpload}
          onBackHome={navigateToHome}
          onTrackOrder={navigateToTrack}
        />
      ) : view === 'upload' ? (
        <UploadPage
          onBackHome={navigateToHome}
          onContinueToReview={navigateToReview}
        />
      ) : view === 'track' ? (
        <QueueTrackingPage onBackHome={navigateToHome} />
      ) : (
        <HomePage
          onStartPrinting={navigateToUpload}
          onTrackOrder={() => navigateToTrack()}
        />
      )}
    </PrintOrderProvider>
  );
}

export default App;
