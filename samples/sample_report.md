# Predictive Maintenance of Industrial Water Pumps Using Machine Learning

Final-year engineering project (PFE) - fictional sample report used to demonstrate Jury PFE AI.
Student: Sample Student · Host company: AquaFlow Industries (fictional) · Duration: 6 months

# Acknowledgements

I thank my academic supervisor and my company supervisor for their guidance during this internship.

# General Introduction

Industrial water pumps are critical equipment in water treatment plants. An unexpected failure stops a
production line, causes water distribution interruptions and leads to expensive emergency repairs. In the
host company, maintenance is currently either corrective (repair after failure) or preventive (fixed
schedule every 3 months), which replaces parts that are still in good condition and still misses failures
that occur between two inspections.

The goal of this project is to predict pump failures several days in advance from sensor data
(vibration, temperature, pressure, motor current), so that maintenance can be planned before the failure.
This report presents the context, the state of the art, the proposed solution, its implementation, the
results obtained and the perspectives.

# 1. Context and Problem Statement

## 1.1 Host organization

AquaFlow Industries operates 4 water treatment plants with a total of 120 centrifugal pumps. Each pump is
equipped with 4 sensors sampled every minute and stored in a SCADA historian since 2021.

## 1.2 Problem statement

Between 2021 and 2023, the company recorded 37 unplanned pump failures. Each failure cost on average
18,000 EUR (repair, downtime, overtime). The maintenance team spends about 30% of its time on corrective
interventions. The question addressed by this project is: can we detect the early signs of a failure from
the sensor data, early enough (at least 72 hours before) to plan an intervention?

## 1.3 Objectives

- Build a dataset linking sensor history and maintenance records.
- Train a model that predicts a failure within the next 72 hours.
- Deliver a dashboard usable by the maintenance team.
- Reach a recall of at least 80% with fewer than 2 false alarms per pump per month.

# 2. State of the Art

Predictive maintenance approaches can be grouped into three families [1]:

- Physics-based models, which simulate the degradation of components. They are accurate but require a
  detailed model of each pump type, which the company does not have.
- Threshold-based monitoring, already available in the SCADA system: an alarm is raised when vibration
  exceeds a fixed value. It is simple but detects failures too late (often less than 6 hours before).
- Data-driven models: classical machine learning (Random Forest, Gradient Boosting) on engineered
  features [2], and deep learning on raw time series (LSTM, 1D CNN) [3]. Deep learning gives good results
  on large datasets but needs thousands of labelled failures.

Commercial solutions exist (for example vendor condition-monitoring platforms), but they require new
sensors and an annual license that the company considered too expensive for the pilot.

Table 1 compares these approaches on four criteria: data needed, interpretability, cost and detection delay.
Given only 37 failures, we chose a data-driven approach with classical machine learning, which works with
small datasets and remains interpretable for maintenance technicians.

# 3. Methodology and Design

## 3.1 Approach

The project followed the CRISP-DM methodology: business understanding, data understanding, data
preparation, modelling, evaluation and deployment. Each phase was validated with the company supervisor
during a weekly meeting.

## 3.2 Architecture

Figure 1 shows the architecture. Data is extracted every night from the SCADA historian, cleaned and
aggregated into 1-hour windows by a Python pipeline, then stored in a PostgreSQL database. The model is
retrained every month. A FastAPI service exposes the predictions, and a Grafana dashboard displays the
risk score of each pump.

## 3.3 Labelling

A window is labelled "failure" if a failure was recorded in the maintenance system within the following
72 hours. This gives a very imbalanced dataset: 0.4% of the windows are positive.

# 4. Implementation

## 4.1 Data preparation

Missing values (3.2% of the data, mostly due to sensor disconnections) were interpolated when the gap was
shorter than 2 hours and removed otherwise. For each 1-hour window we computed 48 features: mean, standard
deviation, maximum, trend over 24 hours, and spectral energy of the vibration signal.

## 4.2 Model

We compared Logistic Regression, Random Forest and XGBoost. XGBoost was selected for its performance on
tabular data and its support of class weights to handle the imbalance. Hyperparameters were tuned with a
time-based cross-validation (training on the past, testing on the future) to avoid data leakage.

## 4.3 Deployment

The model is packaged in a Docker container. Figure 2 shows the dashboard: each pump has a risk score
between 0 and 1 and an alert is sent by e-mail when the score exceeds 0.7 for 3 consecutive hours.

# 5. Results and Evaluation

The models were evaluated on the last 8 months of data (11 failures), never seen during training.

| Model | Recall | Precision | False alarms / pump / month |
|---|---|---|---|
| Threshold alarm (current) | 45% | 60% | 0.3 |
| Logistic Regression | 64% | 21% | 2.9 |
| Random Forest | 73% | 34% | 1.6 |
| XGBoost | 82% | 38% | 1.4 |

Table 2: Results on the test period.

XGBoost detected 9 of the 11 failures, on average 4.1 days before the failure. The most important features
were the vibration trend and the motor current variance (Figure 3). Based on the average cost of a failure,
the company estimates potential savings of 120,000 EUR per year if 80% of the failures are avoided.

# 6. Limitations

- The test set contains only 11 failures; the confidence interval of the recall is wide.
- The two missed failures were electrical failures, which do not show any sign in vibration data.
- The model was trained on one pump model; its behaviour on other pump types is unknown.
- The 0.7 alert threshold was chosen with the maintenance team and was not formally optimized.

# General Conclusion and Perspectives

This project showed that failures of industrial pumps can be predicted several days in advance with a
classical machine-learning model trained on existing sensor data, without new hardware. The prototype is
deployed on one plant and used by the maintenance team.

Perspectives: extend the model to the 3 other plants, add electrical measurements to detect electrical
failures, estimate the remaining useful life instead of a binary prediction, and measure the real savings
after one year of use.

# References

[1] R. K. Mobley, An Introduction to Predictive Maintenance, Butterworth-Heinemann, 2002.
[2] T. Chen, C. Guestrin, XGBoost: A Scalable Tree Boosting System, KDD 2016.
[3] S. Zheng et al., Long Short-Term Memory Network for Remaining Useful Life Estimation, IEEE ICPHM 2017.
