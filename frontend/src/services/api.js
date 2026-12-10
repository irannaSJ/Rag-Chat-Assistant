// const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

// async function _handleResponse(response) {
//     const data = await response.json().catch(() => ({}));
//     if (!response.ok) {
//         throw new Error(data.detail || `Request failed with status ${response.status}`);
//     }
//     return data;
// }

// export const fetchSources = async () => {
//     const response = await fetch(`${API_BASE_URL}/sources`);
//     return _handleResponse(response);
// };

// export const deleteSource = async (sourceId) => {
//     const response = await fetch(`${API_BASE_URL}/sources/${encodeURIComponent(sourceId)}`, {
//         method: "DELETE",
//     });
//     return _handleResponse(response);
// };

// export const clearAllSources = async () => {
//     const response = await fetch(`${API_BASE_URL}/sources`, {
//         method: "DELETE",
//     });
//     return _handleResponse(response);
// };

// export const ingestPDF = async (file) => {
//     const formData = new FormData();
//     formData.append("file", file);

//     const response = await fetch(`${API_BASE_URL}/ingest/pdf`, {
//         method: "POST",
//         body: formData,
//     });
//     return _handleResponse(response);
// };

// export const ingestNotesFile = async (file) => {
//     const formData = new FormData();
//     formData.append("file", file);

//     const response = await fetch(`${API_BASE_URL}/ingest/notes`, {
//         method: "POST",
//         body: formData,
//     });
//     return _handleResponse(response);
// };

// export const ingestNotesText = async (title, content) => {
//     const response = await fetch(`${API_BASE_URL}/ingest/notes/text`, {
//         method: "POST",
//         headers: { "Content-Type": "application/json" },
//         body: JSON.stringify({ title, content }),
//     });
//     return _handleResponse(response);
// };

// export const ingestWebsite = async (url) => {
//     const response = await fetch(`${API_BASE_URL}/ingest/website`, {
//         method: "POST",
//         headers: { "Content-Type": "application/json" },
//         body: JSON.stringify({ url }),
//     });
//     return _handleResponse(response);
// };

// export const chatStream = async (query, { onToken, onSources } = {}) => {
//     const response = await fetch(`${API_BASE_URL}/chat-stream`, {
//         method: "POST",
//         headers: { "Content-Type": "application/json" },
//         body: JSON.stringify({ query }),
//     });

//     if (!response.ok || !response.body) {
//         const errData = await response.json().catch(() => ({}));
//         throw new Error(errData.detail || "Streaming failed");
//     }

//     const reader = response.body.getReader();
//     const decoder = new TextDecoder("utf-8");
//     let buffer = "";

//     while (true) {
//         const { value, done } = await reader.read();
//         if (done) break;

//         buffer += decoder.decode(value, { stream: true });
//         const lines = buffer.split("\n");
//         buffer = lines.pop() || "";

//         for (const line of lines) {
//             const trimmed = line.trim();
//             if (!trimmed) continue;

//             try {
//                 const event = JSON.parse(trimmed);
//                 if (event.type === "sources" && onSources) {
//                     onSources(event.sources || []);
//                 } else if (event.type === "token" && onToken) {
//                     onToken(event.content || "");
//                 }
//             } catch {
//                 // Fallback if plain text is ever emitted
//                 if (onToken) onToken(trimmed);
//             }
//         }
//     }

//     // Flush any remaining buffered line
//     if (buffer.trim()) {
//         try {
//             const event = JSON.parse(buffer.trim());
//             if (event.type === "sources" && onSources) {
//                 onSources(event.sources || []);
//             } else if (event.type === "token" && onToken) {
//                 onToken(event.content || "");
//             }
//         } catch {
//             if (onToken) onToken(buffer);
//         }
//     }
// };



const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

const TOKEN_KEY = "rag_auth_token";
const USER_KEY = "rag_auth_user";

export const getStoredToken = () => localStorage.getItem(TOKEN_KEY);
export const getStoredUser = () => {
    try{
        const raw = localStorage.getItem(USER_KEY);
        return raw ? JSON.parse(raw) : null
    }catch{
        return null;
    }
}

export const saveSession= (token, user) =>{
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(user))
}

export const clearSession = () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
}


function _authHeaders(extra = {}) {
    const token = getStoredToken();
    return token
    ? { ...extra, Authorization : `Bearer ${token}`}
    :{...extra};
}

async function _handleResponse(response) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401){
        clearSession();
        window.dispatchEvent(new Event("rag-unauthorized"));
        throw new Error(data.detail || "Session expired. Please sign in again.");
    }
    if( !response.ok){
        throw new Error(data.detail || `Request failed with status ${response.status}`);
    }
    return data;
}

export const registerUser = async(username , password ) => {
    const response = await fetch(`${API_BASE_URL}/auth/register`,{
        method : "POST",
        headers : {"Content-Type":"application/json"},
        body:JSON.stringify({username, password}),
    });
    const data = await _handleResponse(response)
    saveSession(data.access_token, data.user)
    return data
}

export const loginUser = async (username, password) => {
    const response = await fetch(`${API_BASE_URL}/auth/login`,{
        method : "POST",
        headers : {"Content-Type":"application/json"},
        body : JSON.stringify({username,password})
    });
    const data = await _handleResponse(response);
    saveSession(data.access_token, data.user);
    return data;
}


export const fetchSources = async () => {
    const response = await fetch(`${API_BASE_URL}/sources`,{
        headers : _authHeaders(),
    });
    return _handleResponse(response)
}

export const deleteSource = async (sourceId) => {
    const response = await fetch(`${API_BASE_URL}/sources/${encodeURIComponent(sourceId)}`, {
        method: "DELETE",
        headers: _authHeaders(),
    });
    return _handleResponse(response);
};

export const clearAllSources = async () => {
    const response = await fetch(`${API_BASE_URL}/sources`, {
        method: "DELETE",
        headers: _authHeaders(),
    });
    return _handleResponse(response);
};




export const ingestAuto = async ({ files = [], text = "" }) => {
    const formData = new FormData();
    for (const file of files) {
        formData.append("files", file);
    }
    if (text.trim()) {
        formData.append("text", text.trim());
    }

    const response = await fetch(`${API_BASE_URL}/ingest/auto`, {
        method: "POST",
        headers: _authHeaders(),
        body: formData,
    });
    return _handleResponse(response);
};




export const ingestPDF =  async(file) => {
    const formData = new FormData();
    formData.append("file",file);

    const response = await fetch(`${API_BASE_URL}/ingest/pdf`, {
        method : "POST",
        headers: _authHeaders(),
        body : formData,
    });
    return _handleResponse(response);
}

export const ingestNotesFile = async (file) => {
    const formData = new FormData();
    formData.append("file", file);

    const response = await fetch(`${API_BASE_URL}/ingest/notes`, {
        method: "POST",
        headers: _authHeaders(),
        body: formData,
    });
    return _handleResponse(response);
};

export const ingestNotesText = async (title, content) => {
    const response = await fetch(`${API_BASE_URL}/ingest/notes/text`, {
        method: "POST",
        headers: _authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ title, content }),
    });
    return _handleResponse(response);
};

export const ingestWebsite = async (url) => {
    const response = await fetch(`${API_BASE_URL}/ingest/website`, {
        method: "POST",
        headers: _authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ url }),
    });
    return _handleResponse(response);
};


export const chatStream = async (query, { onToken, onSources } = {}) => {
    const response = await fetch(`${API_BASE_URL}/chat-stream`, {
        method: "POST",
        headers: _authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ query }),
    });

    if (response.status === 401) {
        clearSession();
        window.dispatchEvent(new Event("rag-unauthorized"));
        throw new Error("Session expired. Please sign in again.");
    }

    if (!response.ok || !response.body) {
        const errData = await response.json().catch(() => ({}));
        throw new Error(errData.detail || "Streaming failed");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed) continue;

            try {
                const event = JSON.parse(trimmed);
                if (event.type === "sources" && onSources) {
                    onSources(event.sources || []);
                } else if (event.type === "token" && onToken) {
                    onToken(event.content || "");
                }
            } catch {
                if (onToken) onToken(trimmed);
            }
        }
    }

    if (buffer.trim()) {
        try {
            const event = JSON.parse(buffer.trim());
            if (event.type === "sources" && onSources) {
                onSources(event.sources || []);
            } else if (event.type === "token" && onToken) {
                onToken(event.content || "");
            }
        } catch {
            if (onToken) onToken(buffer);
        }
    }
};