import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import Sidebar from './Sidebar';
import ThemeToggle from './ui/ThemeToggle';

export default function Header({ setView, darkMode, setDarkMode, onBack }) {
    const [scrolled, setScrolled] = useState(false);
    const [menuOpen, setMenuOpen] = useState(false);
    const { user, openLoginModal } = useAuth();
    const navigate = useNavigate();

    useEffect(() => {
        const handleScroll = () => setScrolled(window.scrollY > 8);
        window.addEventListener('scroll', handleScroll, { passive: true });
        return () => window.removeEventListener('scroll', handleScroll);
    }, []);

    const handleNav = (targetView) => {
        if (setView) setView(targetView);
        else if (targetView === 'home' && onBack) onBack();
    };

    return (
        <header
            className={`sticky top-0 z-header transition-[background-color,border-color] duration-200 ${scrolled
                ? 'border-b border-slate-200/70 bg-white/80 backdrop-blur-xl backdrop-saturate-150 dark:border-slate-800/70 dark:bg-slate-950/80'
                : 'border-b border-transparent bg-transparent'}`}
        >
            <div className="mx-auto flex h-14 max-w-5xl items-center justify-between gap-3 px-4">
                <div className="flex min-w-0 items-center gap-1">
                    <button
                        id="sidebar-toggle-btn"
                        onClick={() => setMenuOpen(true)}
                        aria-label="Abrir menú"
                        aria-expanded={menuOpen}
        aria-controls="desktop-sidebar"
                        className="-ml-2 hidden size-9 shrink-0 items-center justify-center rounded-lg text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white md:flex focus-ring"
                    >
                        <span className="material-icons-round text-[20px]" aria-hidden="true">menu</span>
                    </button>

                    <button
                        onClick={() => navigate('/')}
                        className="min-h-11 rounded-lg text-[15px] font-medium tracking-[-0.01em] text-slate-900 dark:text-white focus-ring"
                        aria-label="Ir al inicio"
                    >
                        Bot DNI
                    </button>
                </div>

                <div className="flex items-center gap-1">
                    {user ? (
                        <button
                            onClick={() => navigate('/tienda')}
                            aria-label="Mi cuenta y créditos"
                            className="mr-1 flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-full bg-slate-100 text-[12px] font-medium text-slate-700 transition-colors hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700 focus-ring"
                        >
                            {user.avatar_url ? (
                                <img src={user.avatar_url} alt="" className="h-full w-full object-cover" />
                            ) : (
                                user.full_name?.charAt(0).toUpperCase() || 'U'
                            )}
                        </button>
                    ) : (
                        <button
                            onClick={openLoginModal}
                            className="mr-1 flex h-8 items-center rounded-lg bg-slate-900 px-3 text-[12px] font-medium text-white transition-colors hover:bg-slate-700 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200 focus-ring"
                        >
                            Ingresar
                        </button>
                    )}
                    <ThemeToggle darkMode={darkMode} setDarkMode={setDarkMode} />
                </div>
            </div>

            <Sidebar isOpen={menuOpen} onClose={() => setMenuOpen(false)} onNav={handleNav} />
        </header>
    );
}
