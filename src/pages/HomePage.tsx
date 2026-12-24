import { useCallback, useState } from 'react';
import { Navbar } from '../components/Navbar';
import { HeroSection } from '../components/HeroSection';
import { HowItWorksSection } from '../components/HowItWorksSection';
import { FeaturesSection } from '../components/FeaturesSection';
import { PricingSection } from '../components/PricingSection';
import { Footer } from '../components/Footer';
import {
  FeatureNoticeModal,
  type NoticeKind,
} from '../components/FeatureNoticeModal';

interface HomePageProps {
  onStartPrinting: () => void;
  onTrackOrder: () => void;
}

export function HomePage({ onStartPrinting, onTrackOrder }: HomePageProps) {
  const [activeNotice, setActiveNotice] = useState<NoticeKind>(null);

  const handleOpenNotice = useCallback(
    (notice: Exclude<NoticeKind, null>) => {
      if (notice === 'start-printing') {
        onStartPrinting();
        return;
      }
      if (notice === 'track-order') {
        onTrackOrder();
        return;
      }
      setActiveNotice(notice);
    },
    [onStartPrinting, onTrackOrder]
  );

  const handleCloseNotice = useCallback(() => {
    setActiveNotice(null);
  }, []);

  return (
    <div className="hp-page" data-theme="dark">
      <Navbar onOpenNotice={handleOpenNotice} />

      <main className="hp-main">
        <HeroSection onOpenNotice={handleOpenNotice} />
        <HowItWorksSection />
        <FeaturesSection />
        <PricingSection onOpenNotice={handleOpenNotice} />
      </main>

      <Footer onOpenNotice={handleOpenNotice} />

      <FeatureNoticeModal notice={activeNotice} onClose={handleCloseNotice} />
    </div>
  );
}

