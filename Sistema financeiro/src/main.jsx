import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';
import './premium.css';

const initialTheme=localStorage.getItem('fm-theme')==='dark'?'dark':'light';
document.documentElement.dataset.theme=initialTheme;
document.querySelector('meta[name="theme-color"]')?.setAttribute('content',initialTheme==='dark'?'#171714':'#faf9f6');

createRoot(document.getElementById('root')).render(<React.StrictMode><App /></React.StrictMode>);
