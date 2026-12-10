import { useEffect, useState } from "react";
import "./styles/global.css";
import Auth from "./components/Auth";
import Ingest from "./components/Ingest";
import Chat from "./components/Chat";
import {
    clearAllSources,
    clearSession,
    deleteSource,
    fetchSources,
    getStoredToken,
    getStoredUser,
} from "./services/api";

function App() {
    const [user, setUser] = useState(() => (getStoredToken() ? getStoredUser() : null));
    const [sources, setSources] = useState([]);
    const [loadingSources, setLoadingSources] = useState(false);
    const [theme, setTheme] = useState(() => localStorage.getItem("theme") || "light");
    const [isSidebarOpen, setSidebarOpen] = useState(true);

    useEffect(() => {
        const handleResize = () => {
            setSidebarOpen(window.innerWidth >= 768);
        };
        handleResize();
        window.addEventListener("resize", handleResize);
        return () => window.removeEventListener("resize", handleResize);
    }, []);

    useEffect(() => {
        document.documentElement.setAttribute("data-theme", theme);
        localStorage.setItem("theme", theme);
    }, [theme]);

    // Auto-logout if any request returns 401
    useEffect(() => {
        const handleUnauthorized = () => {
            setUser(null);
            setSources([]);
        };
        window.addEventListener("rag-unauthorized", handleUnauthorized);
        return () => window.removeEventListener("rag-unauthorized", handleUnauthorized);
    }, []);

    const loadExistingSources = async () => {
        if (!getStoredToken()) return;
        setLoadingSources(true);
        try {
            const data = await fetchSources();
            setSources(data.sources || []);
        } catch (err) {
            console.error("Failed to fetch user sources:", err);
        } finally {
            setLoadingSources(false);
        }
    };

    useEffect(() => {
        if (user) {
            loadExistingSources();
        } else {
            setSources([]);
        }
    }, [user]);

    const handleLogout = () => {
        clearSession();
        setUser(null);
        setSources([]);
    };

    const toggleTheme = () => {
        setTheme((prev) => (prev === "light" ? "dark" : "light"));
    };

    const handleDeleteSource = async (sourceId) => {
        try {
            const data = await deleteSource(sourceId);
            setSources(data.sources || []);
        } catch (err) {
            console.error("Failed to remove source:", err);
        }
    };

    const handleClearAll = async () => {
        try {
            await clearAllSources();
            setSources([]);
        } catch (err) {
            console.error("Failed to clear sources:", err);
        }
    };

    const getSourceIcon = (type) => {
        if (type === "PDF") return "ri-file-pdf-2-line";
        if (type === "WEBSITE") return "ri-global-line";
        if (type === "IMAGE") return "ri-image-2-line";
        if (type === "DOCX") return "ri-file-word-2-line";
        if (type === "WEBSITE") return "ri-global-line";
        return "ri-sticky-note-line";
    };

    if (!user) {
        return <Auth onAuthSuccess={(loggedInUser) => setUser(loggedInUser)} />;
    }

    return (
        <div className="app-container">
            {!isSidebarOpen && (
                <button
                    type="button"
                    className="menu-btn"
                    onClick={() => setSidebarOpen(true)}
                    title="Open Sidebar"
                >
                    <i className="ri-menu-line"></i>
                </button>
            )}

            <aside className={`sidebar ${isSidebarOpen ? "" : "collapsed"}`}>
                <div className="sidebar-content">
                    <div className="sidebar-header">
                        <h1>RAG Assistant</h1>
                        <button
                            type="button"
                            className="menu-btn"
                            style={{ position: "static" }}
                            onClick={() => setSidebarOpen(false)}
                            title="Collapse Sidebar"
                        >
                            <i className="ri-menu-fold-line"></i>
                        </button>
                    </div>

                    <Ingest onIngestComplete={loadExistingSources} />

                    <div className="sources-section">
                        <div className="sources-header">
                            <span>My Knowledge Base ({sources.length})</span>
                            {sources.length > 0 && (
                                <button
                                    type="button"
                                    className="clear-all-link"
                                    onClick={handleClearAll}
                                >
                                    Clear All
                                </button>
                            )}
                        </div>

                        {loadingSources ? (
                            <p className="empty-sources-text">Loading your sources...</p>
                        ) : sources.length === 0 ? (
                            <p className="empty-sources-text">
                                Your private workspace is empty. Add a PDF, URL, or note above.
                            </p>
                        ) : (
                            <ul className="sources-list">
                                {sources.map((src) => (
                                    <li key={src.source_id} className="source-item">
                                        <i
                                            className={`${getSourceIcon(src.source_type)} source-type-icon`}
                                        ></i>
                                        <div className="source-item-info">
                                            <span
                                                className="source-item-name"
                                                title={src.source_name}
                                            >
                                                {src.source_name}
                                            </span>
                                            <span className="source-item-meta">
                                                {src.source_type} • {src.chunk_count} chunks
                                            </span>
                                        </div>
                                        <button
                                            type="button"
                                            className="source-delete-btn"
                                            onClick={() => handleDeleteSource(src.source_id)}
                                            title="Remove source"
                                        >
                                            <i className="ri-close-line"></i>
                                        </button>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </div>

                    <div className="sidebar-footer">
                        <div className="user-account-bar">
                            <span className="user-badge">
                                <i className="ri-user-3-line"></i> {user.username}
                            </span>
                            <button
                                type="button"
                                className="logout-btn"
                                onClick={handleLogout}
                                title="Sign out"
                            >
                                <i className="ri-logout-box-r-line"></i> Logout
                            </button>
                        </div>

                        <button type="button" className="theme-btn" onClick={toggleTheme}>
                            {theme === "light" ? (
                                <>
                                    <i className="ri-moon-line"></i> Dark Mode
                                </>
                            ) : (
                                <>
                                    <i className="ri-sun-line"></i> Light Mode
                                </>
                            )}
                        </button>
                    </div>
                </div>
            </aside>

            <main className="main-content">
                {sources.length > 0 ? (
                    <Chat key={user.user_id} sources={sources} />
                ) : (
                    <div className="welcome-empty-state">
                        <div className="welcome-emoji">🔒</div>
                        <h2>Welcome, {user.username}!</h2>
                        <p>
                            Your documents are isolated to your account. Upload PDFs, URLs, or
                            notes in the sidebar to start chatting.
                        </p>
                    </div>
                )}
            </main>
        </div>
    );
}

export default App;