"""Comparison-only classifiers with a shared string-label interface."""
import numpy as np
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.preprocessing import LabelEncoder


class BoostedClassifier(ClassifierMixin, BaseEstimator):
    def __init__(self, name):
        self.name = name

    def fit(self, X, y):
        self.labels_ = LabelEncoder().fit(y)
        self.classes_ = self.labels_.classes_
        if self.name == 'XGBoost':
            from xgboost import XGBClassifier
            self.estimator_ = XGBClassifier(n_estimators=80, max_depth=5,
                learning_rate=0.15, tree_method='hist', n_jobs=3, random_state=42)
        elif self.name == 'CatBoost':
            from catboost import CatBoostClassifier
            self.estimator_ = CatBoostClassifier(iterations=100, depth=5,
                learning_rate=0.15, random_seed=42, thread_count=3,
                allow_writing_files=False, verbose=False)
        else:
            raise ValueError('Unknown boosting method.')
        self.estimator_.fit(X, self.labels_.transform(y))
        return self

    def predict(self, X):
        encoded = np.asarray(self.estimator_.predict(X)).reshape(-1).astype(int)
        return self.labels_.inverse_transform(encoded)
