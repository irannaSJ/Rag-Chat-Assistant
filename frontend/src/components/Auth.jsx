import { useState } from "react";
import { loginUser, registerUser } from "../services/api";

function Auth({ onAuthSuccess }) {
    const [isRegister, setIsRegister] = useState(false);
    const [username, setUsername] = useState("");
    const [password, setPassword] = useState("");
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(false);

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError("");
        setLoading(true);

        try {
            const data = isRegister
                ? await registerUser(username, password)
                : await loginUser(username, password);
            onAuthSuccess(data.user);
        } catch (err) {
            setError(err.message || "Authentication failed");
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="auth-page">
            <div className="auth-card">
                <div className="auth-header">
                    <div className="auth-logo">
                        <i className="ri-shield-keyhole-line"></i>
                    </div>
                    <h2>{isRegister ? "Create Account" : "Welcome Back"}</h2>
                    <p>
                        {isRegister
                            ? "Create a private workspace for your documents."
                            : "Sign in to access your private knowledge base."}
                    </p>
                </div>

                <form onSubmit={handleSubmit} className="auth-form">
                    <div className="auth-field">
                        <label htmlFor="username">Username</label>
                        <input
                            id="username"
                            type="text"
                            placeholder="e.g. iranna"
                            value={username}
                            onChange={(e) => setUsername(e.target.value)}
                            required
                            minLength={3}
                            autoComplete="username"
                        />
                    </div>

                    <div className="auth-field">
                        <label htmlFor="password">Password</label>
                        <input
                            id="password"
                            type="password"
                            placeholder="Minimum 6 characters"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            required
                            minLength={6}
                            autoComplete={isRegister ? "new-password" : "current-password"}
                        />
                    </div>

                    {error && <p className="auth-error">{error}</p>}

                    <button type="submit" className="auth-submit-btn" disabled={loading}>
                        {loading
                            ? "Please wait..."
                            : isRegister
                              ? "Create Private Workspace"
                              : "Sign In"}
                    </button>
                </form>

                <div className="auth-switch">
                    <span>
                        {isRegister ? "Already have an account?" : "Don't have an account?"}
                    </span>
                    <button
                        type="button"
                        onClick={() => {
                            setIsRegister((prev) => !prev);
                            setError("");
                        }}
                    >
                        {isRegister ? "Sign In" : "Register"}
                    </button>
                </div>
            </div>
        </div>
    );
}

export default Auth;